#!/usr/bin/env python3
"""
Step 2 - ETL. Raw source extracts -> validated canonical star schema in SQLite.

This is the layer that makes the dashboard dataset-agnostic. It reads a mapping
file (config/mappings/*.yml) and the schema contract (config/schema_contract.yml),
then:

  extract   read each source file named in the mapping
  conform   rename source columns to canonical names, cast types, parse dates
  derive    fill anything the source does not carry (order_value, OTIF flags,
            lead times, inventory value, safety stock, ABC class, dimensions
            rebuilt from the facts when a master file is missing)
  validate  nulls in keys, negative quantities, orphan foreign keys, duplicates,
            impossible dates - each one logged and quarantined, never silently
            dropped
  load      surrogate-keyed dims + facts written to db/aquaforce_scm.db

Run:  python src/02_build_warehouse.py --mapping config/mappings/aquaforce_erp_wms.yml
"""
from __future__ import annotations

import argparse
import contextlib
import pathlib
import sqlite3
import sys
import numpy as np
import pandas as pd
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
DQ: list[dict] = []


def log(check: str, table: str, severity: str, rows: int, detail: str) -> None:
    DQ.append(
        {"check": check, "table": table, "severity": severity, "rows_affected": int(rows), "detail": detail}
    )
    if rows:
        mark = {"ERROR": "!!", "WARN": " *", "INFO": "  "}[severity]
        print(f"{mark} [{table}] {check}: {rows:,} - {detail}")


# ----------------------------------------------------------------------------
# extract + conform
# ----------------------------------------------------------------------------
def read_table(name: str, spec: dict, mapping: dict) -> pd.DataFrame | None:
    path = ROOT / spec["path"]
    if not path.exists():
        log("source_missing", name, "WARN", 0, f"{spec['path']} not found - will derive if possible")
        return None

    opts = mapping.get("defaults", {}).get("csv_options", {}) or {}
    df = pd.read_csv(path, dtype=str, keep_default_na=True, **opts)
    raw_rows = len(df)

    cols = spec.get("columns", {})
    missing = [src for src in cols.values() if src not in df.columns]
    if missing:
        raise SystemExit(
            f"Mapping error in table '{name}': source column(s) {missing} not in {path.name}. "
            f"Available: {list(df.columns)}"
        )

    out = df[list(cols.values())].copy()
    out.columns = list(cols.keys())

    if mapping.get("defaults", {}).get("drop_exact_duplicates", True):
        before = len(out)
        out = out.drop_duplicates()
        log("exact_duplicates", name, "WARN", before - len(out), "identical rows removed")

    for field, fmt in (spec.get("date_formats") or {}).items():
        if field in out.columns:
            out[field] = pd.to_datetime(out[field], format=fmt, errors="coerce")
    for field in out.columns:
        if field.endswith(("_date", "_dt")) and not pd.api.types.is_datetime64_any_dtype(out[field]):
            out[field] = pd.to_datetime(out[field], errors="coerce", dayfirst=True)

    log("rows_read", name, "INFO", raw_rows, f"from {path.name}")
    return out


def cast_types(df: pd.DataFrame, table: str, contract: dict) -> pd.DataFrame:
    fields = contract.get(table, {}).get("fields", {})
    for col, rule in fields.items():
        if col not in df.columns:
            continue
        t = rule["type"]
        if t == "int":
            df[col] = pd.to_numeric(df[col], errors="coerce").round().astype("Int64")
        elif t == "float":
            df[col] = pd.to_numeric(df[col], errors="coerce")
        elif t == "date":
            if not pd.api.types.is_datetime64_any_dtype(df[col]):
                df[col] = pd.to_datetime(df[col], errors="coerce")
        else:
            df[col] = df[col].astype("string").str.strip()
    return df


def ensure_optional(df: pd.DataFrame, table: str, contract: dict) -> pd.DataFrame:
    """Any optional field the source does not carry is added as empty, so every
    downstream derivation can assume the column exists."""
    added = []
    for col, rule in contract.get(table, {}).get("fields", {}).items():
        if col not in df.columns and not rule.get("required"):
            df[col] = rule.get("default", pd.NA)
            added.append(col)
    if added:
        log("column_absent", table, "WARN", len(df), f"not supplied by source, will derive/default: {added}")
    return df


def require(df: pd.DataFrame, table: str, contract: dict) -> pd.DataFrame:
    """Drop rows missing a required field; quarantine them."""
    fields = contract.get(table, {}).get("fields", {})
    req = [c for c, r in fields.items() if r.get("required")]
    have = [c for c in req if c in df.columns]
    absent = [c for c in req if c not in df.columns]
    if absent:
        raise SystemExit(f"Contract breach: table '{table}' is missing required field(s) {absent}")
    bad = df[have].isna().any(axis=1)
    log("null_required_key", table, "ERROR" if bad.sum() else "INFO", bad.sum(), f"required fields {have}")
    quarantine(df[bad], table, "null in required field")
    return df[~bad].copy()


QUARANTINE: list[pd.DataFrame] = []


def quarantine(df: pd.DataFrame, table: str, reason: str) -> None:
    if len(df):
        q = df.copy()
        q.insert(0, "_reason", reason)
        q.insert(0, "_table", table)
        QUARANTINE.append(q)


# ----------------------------------------------------------------------------
# dimension building
# ----------------------------------------------------------------------------
def build_dim(df: pd.DataFrame | None, table: str, key: str, fallback_ids: pd.Series, contract: dict) -> pd.DataFrame:
    """Use the master file if present; otherwise synthesise the dimension from
    the ids observed in the facts, so the model never loses rows."""
    fields = contract[table]["fields"]
    ids = pd.Series(sorted(fallback_ids.dropna().unique()), name=key, dtype="string")

    if df is None or df.empty:
        dim = ids.to_frame()
        log("dimension_synthesised", table, "WARN", len(dim), "no master file - keys taken from facts")
    else:
        dim = df.drop_duplicates(subset=[key]).copy()
        unknown = ids[~ids.isin(dim[key])]
        if len(unknown):
            dim = pd.concat([dim, unknown.to_frame()], ignore_index=True)
            log("orphan_key_added", table, "WARN", len(unknown), "ids in facts but not in master")

    for col, rule in fields.items():
        if col not in dim.columns:
            default = rule.get("default")
            dim[col] = dim[key] if default == key or default == f"{key}" else default
        if rule.get("type") == "string":
            dim[col] = dim[col].astype("string")
    dim = dim[list(fields.keys())]
    for col, rule in fields.items():
        if rule.get("default") is not None:
            dim[col] = dim[col].fillna(rule["default"])
    return dim.reset_index(drop=True)


def build_dim_date(start: pd.Timestamp, end: pd.Timestamp, fy_start_month: int = 1) -> pd.DataFrame:
    days = pd.date_range(start.normalize(), end.normalize(), freq="D")
    d = pd.DataFrame({"date": days})
    d["date_key"] = d["date"].dt.strftime("%Y%m%d").astype(int)
    d["year"] = d["date"].dt.year
    d["quarter"] = "Q" + d["date"].dt.quarter.astype(str)
    d["month_no"] = d["date"].dt.month
    d["month_name"] = d["date"].dt.strftime("%b")
    d["year_month"] = d["date"].dt.strftime("%Y-%m")
    d["week_no"] = d["date"].dt.isocalendar().week.astype(int)
    d["day_of_week"] = d["date"].dt.strftime("%a")
    d["is_weekend"] = d["date"].dt.day_of_week.isin([5, 6]).astype(int)
    shifted = d["date"] - pd.DateOffset(months=fy_start_month - 1)
    d["fiscal_year"] = shifted.dt.year
    d["fiscal_quarter"] = "FQ" + shifted.dt.quarter.astype(str)
    d["date"] = d["date"].dt.strftime("%Y-%m-%d")
    return d[
        ["date_key", "date", "year", "quarter", "month_no", "month_name", "year_month",
         "week_no", "day_of_week", "is_weekend", "fiscal_year", "fiscal_quarter"]
    ]


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mapping", default=str(ROOT / "config" / "mappings" / "aquaforce_erp_wms.yml"))
    ap.add_argument("--contract", default=str(ROOT / "config" / "schema_contract.yml"))
    ap.add_argument("--db", default=str(ROOT / "db" / "aquaforce_scm.db"))
    args = ap.parse_args()

    mapping = yaml.safe_load(open(args.mapping))
    contract = yaml.safe_load(open(args.contract))
    rules = contract["rules"]
    print(f"source: {mapping['source_name']}\n")

    raw = {name: read_table(name, spec, mapping) for name, spec in mapping["tables"].items()}
    for name in ("orders", "shipments", "inventory"):
        if raw.get(name) is None:
            raise SystemExit(f"'{name}' is mandatory and was not found. Check the mapping paths.")

    orders = cast_types(raw["orders"], "orders", contract)
    ships = cast_types(raw["shipments"], "shipments", contract)
    inv = cast_types(raw["inventory"], "inventory", contract)
    orders = require(orders, "orders", contract)
    ships = require(ships, "shipments", contract)
    inv = require(inv, "inventory", contract)
    orders = ensure_optional(orders, "orders", contract)
    ships = ensure_optional(ships, "shipments", contract)
    inv = ensure_optional(inv, "inventory", contract)
    # pd.NA -> np.nan, then let pandas settle the column dtypes explicitly.
    # pandas 2 needs the opt-in flag to avoid a FutureWarning; pandas 3 does this by default.
    downcast_opt = (
        pd.option_context("future.no_silent_downcasting", True)
        if int(pd.__version__.split(".")[0]) < 3
        else contextlib.nullcontext()
    )
    with downcast_opt:
        orders, ships, inv = (
            df.replace({pd.NA: np.nan}).infer_objects() for df in (orders, ships, inv)
        )

    products = cast_types(raw["products"], "products", contract) if raw.get("products") is not None else None
    locations = cast_types(raw["locations"], "locations", contract) if raw.get("locations") is not None else None
    vendors = cast_types(raw["vendors"], "vendors", contract) if raw.get("vendors") is not None else None

    # --- dimensions ------------------------------------------------------
    dim_product = build_dim(
        products, "products", "product_id",
        pd.concat([orders["product_id"], ships["product_id"], inv["product_id"]]), contract,
    )
    dim_location = build_dim(
        locations, "locations", "location_id",
        pd.concat([orders["location_id"], ships["location_id"], inv["location_id"]]), contract,
    )
    dim_vendor = build_dim(
        vendors, "vendors", "vendor_id",
        pd.concat([orders["vendor_id"], ships.get("vendor_id", pd.Series(dtype="string"))]), contract,
    )

    # vendor promise missing? take the observed median order-to-delivery time
    if dim_vendor["promised_lead_time_days"].isna().all():
        _lt = ships[["order_id", "delivery_date"]].merge(
            orders[["order_id", "order_date", "vendor_id"]].drop_duplicates("order_id"),
            on="order_id", how="inner")
        _lt["d"] = (_lt["delivery_date"] - _lt["order_date"]).dt.days
        med = _lt.groupby("vendor_id")["d"].median()
        dim_vendor["promised_lead_time_days"] = dim_vendor["vendor_id"].map(med).round()
        dim_vendor["promised_lead_time_days"] = dim_vendor["promised_lead_time_days"].fillna(7)
        log("derived_field", "vendors", "WARN", len(dim_vendor),
            "promised_lead_time_days = median observed lead time")
    dim_vendor["promised_lead_time_days"] = pd.to_numeric(
        dim_vendor["promised_lead_time_days"], errors="coerce").fillna(7)

    # ABC class missing? pareto on order value
    if "abc_class" not in dim_product.columns or dim_product["abc_class"].isna().all():
        val = orders.copy()
        val["v"] = pd.to_numeric(val["qty_ordered"], errors="coerce").fillna(0) * pd.to_numeric(
            val.get("unit_price", pd.Series(1, index=val.index)), errors="coerce").fillna(
            val["product_id"].map(dim_product.set_index("product_id")["unit_price"].astype(float))).fillna(1)
        tot = val.groupby("product_id")["v"].sum().sort_values(ascending=False)
        cum = tot.cumsum() / tot.sum()
        dim_product["abc_class"] = dim_product["product_id"].map(
            cum.apply(lambda c: "A" if c <= 0.8 else ("B" if c <= 0.95 else "C"))).fillna("C")
        log("derived_field", "products", "WARN", len(dim_product), "abc_class from pareto on order value")

    # --- derivations: orders ---------------------------------------------
    price_map = pd.to_numeric(dim_product.set_index("product_id")["unit_price"], errors="coerce")
    if orders["unit_price"].isna().all():
        log("derived_field", "orders", "WARN", len(orders), "unit_price taken from product master")
    orders["unit_price"] = pd.to_numeric(orders["unit_price"], errors="coerce").fillna(
        orders["product_id"].map(price_map)).fillna(0.0)
    if orders["order_value"].isna().all():
        orders["order_value"] = orders["qty_ordered"].astype(float) * orders["unit_price"].astype(float)
    if orders["requested_delivery_date"].isna().all():
        lt = dim_vendor.set_index("vendor_id")["promised_lead_time_days"].astype(float)
        orders["requested_delivery_date"] = orders["order_date"] + pd.to_timedelta(
            orders["vendor_id"].map(lt).fillna(7), unit="D"
        )
        log("derived_field", "orders", "WARN", len(orders), "requested_delivery_date from vendor promise")

    neg = orders["qty_ordered"].fillna(0) < 0
    log("negative_quantity", "orders", "ERROR" if neg.sum() else "INFO", neg.sum(), "qty_ordered < 0")
    quarantine(orders[neg], "orders", "negative quantity")
    orders = orders[~neg].copy()

    # --- derivations: shipments ------------------------------------------
    if ships["vendor_id"].isna().all():
        ships = ships.drop(columns=["vendor_id"]).merge(
            orders[["order_id", "vendor_id"]].drop_duplicates("order_id"), on="order_id", how="left")
        log("derived_field", "shipments", "WARN", len(ships), "vendor_id inherited from the order line")
        ships["vendor_key"] = None

    dupe_ship = ships.duplicated(subset=["shipment_id"], keep="first")
    log("duplicate_shipment_id", "shipments", "WARN", dupe_ship.sum(), "same despatch exported twice")
    quarantine(ships[dupe_ship], "shipments", "duplicate shipment_id")
    ships = ships[~dupe_ship].copy()

    ships = ships.merge(
        orders[["order_id", "order_date", "requested_delivery_date", "qty_ordered"]].drop_duplicates("order_id"),
        on="order_id", how="left",
    )
    orphan = ships["order_date"].isna()
    log("orphan_shipment", "shipments", "ERROR" if orphan.sum() else "INFO", orphan.sum(), "no matching order line")
    quarantine(ships[orphan], "shipments", "orphan shipment - no order")
    ships = ships[~orphan].copy()

    bad_seq = ships["ship_date"] < ships["order_date"]
    log("despatch_before_order", "shipments", "WARN", bad_seq.sum(), "ship_date earlier than order_date")

    ships["is_delivered"] = ships["delivery_date"].notna().astype(int)
    open_ship = int((ships["is_delivered"] == 0).sum())
    log("open_shipments", "shipments", "INFO", open_ship,
        f"still in transit - OTIF policy: {rules['open_shipment_policy']}")

    ships["lead_time_days"] = (ships["delivery_date"] - ships["order_date"]).dt.days
    ships["on_time_flag"] = np.where(
        ships["is_delivered"] == 1, (ships["delivery_date"] <= ships["requested_delivery_date"]).astype(int), np.nan
    )
    ships["in_full_flag"] = (ships["qty_shipped"].astype(float) >= ships["qty_ordered"].astype(float)).astype(int)
    ships["otif_flag"] = np.where(
        ships["is_delivered"] == 1, ships["on_time_flag"] * ships["in_full_flag"], np.nan
    )
    if rules["open_shipment_policy"] == "count_as_late":
        ships[["on_time_flag", "otif_flag"]] = ships[["on_time_flag", "otif_flag"]].fillna(0)
    ships["freight_cost"] = pd.to_numeric(ships["freight_cost"], errors="coerce").fillna(0.0)
    ships["carrier"] = ships["carrier"].astype("object").fillna("Unknown")

    # --- derivations: inventory ------------------------------------------
    cost_map = dim_product.set_index("product_id")["unit_cost"].astype(float)
    filled = inv["unit_cost"].isna().sum()
    inv["unit_cost"] = inv["unit_cost"].fillna(inv["product_id"].map(cost_map))
    log("missing_unit_cost", "inventory", "WARN", filled, "back-filled from product master")
    inv["in_transit_qty"] = pd.to_numeric(inv["in_transit_qty"], errors="coerce").fillna(0.0)
    inv["inventory_value"] = inv["on_hand_qty"].astype(float) * inv["unit_cost"].astype(float)

    # trailing-window average daily demand, per product/location
    win = int(rules["demand_window_days"])
    dmd = (
        orders.groupby(["product_id", "location_id", "order_date"])["qty_ordered"].sum().reset_index()
        .rename(columns={"order_date": "snapshot_date", "qty_ordered": "demand_qty"})
    )
    grid = inv[["product_id", "location_id", "snapshot_date"]].drop_duplicates()
    dmd = grid.merge(dmd, on=["product_id", "location_id", "snapshot_date"], how="left")
    dmd["demand_qty"] = dmd["demand_qty"].fillna(0).astype(float)
    dmd = dmd.sort_values("snapshot_date")
    dmd["avg_daily_demand"] = (
        dmd.groupby(["product_id", "location_id"])["demand_qty"]
        .transform(lambda s: s.rolling(win, min_periods=7).mean())
    )
    inv = inv.merge(dmd, on=["product_id", "location_id", "snapshot_date"], how="left")
    inv["avg_daily_demand"] = inv["avg_daily_demand"].fillna(0)

    if inv["safety_stock"].isna().all():
        sd = dmd.groupby(["product_id", "location_id"])["demand_qty"].std().rename("sd").reset_index()
        lt = dim_vendor.set_index("vendor_id")["promised_lead_time_days"].astype(float)
        prod_vendor = orders.drop_duplicates("product_id").set_index("product_id")["vendor_id"]
        sd["lt"] = sd["product_id"].map(prod_vendor).map(lt).fillna(7)
        sd["safety_stock"] = np.ceil(1.65 * sd["sd"] * np.sqrt(sd["lt"]))
        inv = inv.drop(columns=["safety_stock"]).merge(
            sd[["product_id", "location_id", "safety_stock"]], on=["product_id", "location_id"], how="left")
        log("derived_field", "inventory", "WARN", len(inv), "safety_stock calculated (z=1.65)")
    inv["safety_stock"] = inv["safety_stock"].fillna(0)
    inv["days_of_stock"] = np.where(
        inv["avg_daily_demand"] > 0, inv["on_hand_qty"].astype(float) / inv["avg_daily_demand"], 999
    )
    inv["below_safety_flag"] = (inv["on_hand_qty"].astype(float) < inv["safety_stock"].astype(float)).astype(int)
    inv["risk_level"] = np.select(
        [inv["days_of_stock"] <= rules["stockout_risk"]["high_days"],
         inv["days_of_stock"] <= rules["stockout_risk"]["medium_days"]],
        ["High", "Medium"], default="Low",
    )
    inv["stock_status"] = np.select(
        [inv["days_of_stock"] >= rules["inventory_status"]["overstock_cover_days"],
         inv["days_of_stock"] <= rules["inventory_status"]["at_risk_cover_days"]],
        ["Overstock", "At Risk"], default="In Stock",
    )

    # --- surrogate keys ---------------------------------------------------
    dim_product = dim_product.reset_index(drop=True); dim_product.insert(0, "product_key", dim_product.index + 1)
    dim_location = dim_location.reset_index(drop=True); dim_location.insert(0, "location_key", dim_location.index + 1)
    dim_vendor = dim_vendor.reset_index(drop=True); dim_vendor.insert(0, "vendor_key", dim_vendor.index + 1)
    pk = dim_product.set_index("product_id")["product_key"]
    lk = dim_location.set_index("location_id")["location_key"]
    vk = dim_vendor.set_index("vendor_id")["vendor_key"]

    for df in (orders, ships, inv):
        df["product_key"] = df["product_id"].map(pk)
        df["location_key"] = df["location_id"].map(lk)
    for df in (orders, ships):
        df["vendor_key"] = df["vendor_id"].map(vk)

    all_dates = pd.concat([orders["order_date"], ships["ship_date"], inv["snapshot_date"]]).dropna()
    dim_date = build_dim_date(all_dates.min(), all_dates.max())

    def dk(s: pd.Series) -> pd.Series:
        return pd.to_datetime(s).dt.strftime("%Y%m%d").astype("Int64")

    fact_orders = pd.DataFrame({
        "order_id": orders["order_id"], "order_date_key": dk(orders["order_date"]),
        "order_date": orders["order_date"].dt.strftime("%Y-%m-%d"),
        "requested_delivery_date": orders["requested_delivery_date"].dt.strftime("%Y-%m-%d"),
        "product_key": orders["product_key"], "location_key": orders["location_key"],
        "vendor_key": orders["vendor_key"], "qty_ordered": orders["qty_ordered"].astype(float),
        "unit_price": orders["unit_price"].astype(float), "order_value": orders["order_value"].astype(float),
    })
    fact_shipments = pd.DataFrame({
        "shipment_id": ships["shipment_id"], "order_id": ships["order_id"],
        "ship_date_key": dk(ships["ship_date"]), "ship_date": ships["ship_date"].dt.strftime("%Y-%m-%d"),
        "delivery_date": ships["delivery_date"].dt.strftime("%Y-%m-%d"),
        "order_date": ships["order_date"].dt.strftime("%Y-%m-%d"),
        "product_key": ships["product_key"], "location_key": ships["location_key"],
        "vendor_key": ships["vendor_key"], "qty_ordered": ships["qty_ordered"].astype(float),
        "qty_shipped": ships["qty_shipped"].astype(float), "freight_cost": ships["freight_cost"].astype(float),
        "carrier": ships["carrier"], "lead_time_days": ships["lead_time_days"],
        "is_delivered": ships["is_delivered"], "on_time_flag": ships["on_time_flag"],
        "in_full_flag": ships["in_full_flag"], "otif_flag": ships["otif_flag"],
    })
    fact_inventory = pd.DataFrame({
        "snapshot_date_key": dk(inv["snapshot_date"]), "snapshot_date": inv["snapshot_date"].dt.strftime("%Y-%m-%d"),
        "product_key": inv["product_key"], "location_key": inv["location_key"],
        "on_hand_qty": inv["on_hand_qty"].astype(float), "in_transit_qty": inv["in_transit_qty"].astype(float),
        "safety_stock": inv["safety_stock"].astype(float), "unit_cost": inv["unit_cost"].astype(float),
        "inventory_value": inv["inventory_value"].astype(float), "avg_daily_demand": inv["avg_daily_demand"].astype(float),
        "days_of_stock": inv["days_of_stock"].astype(float), "below_safety_flag": inv["below_safety_flag"],
        "risk_level": inv["risk_level"], "stock_status": inv["stock_status"],
    })

    # --- load -------------------------------------------------------------
    db_path = pathlib.Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    tables = {
        "dim_date": dim_date, "dim_product": dim_product, "dim_location": dim_location,
        "dim_vendor": dim_vendor, "fact_orders": fact_orders, "fact_shipments": fact_shipments,
        "fact_inventory_snapshots": fact_inventory,
    }
    for name, df in tables.items():
        df.to_sql(name, con, if_exists="replace", index=False)
    for stmt in [
        "CREATE INDEX IF NOT EXISTS ix_fo_prod ON fact_orders(product_key)",
        "CREATE INDEX IF NOT EXISTS ix_fo_date ON fact_orders(order_date_key)",
        "CREATE INDEX IF NOT EXISTS ix_fs_date ON fact_shipments(ship_date_key)",
        "CREATE INDEX IF NOT EXISTS ix_fs_vend ON fact_shipments(vendor_key)",
        "CREATE INDEX IF NOT EXISTS ix_fi_date ON fact_inventory_snapshots(snapshot_date_key)",
        "CREATE INDEX IF NOT EXISTS ix_fi_prod ON fact_inventory_snapshots(product_key)",
    ]:
        con.execute(stmt)
    con.commit()

    dq = pd.DataFrame(DQ)
    dq.to_sql("etl_data_quality_log", con, if_exists="replace", index=False)
    (ROOT / "data" / "quality").mkdir(parents=True, exist_ok=True)
    dq.to_csv(ROOT / "data" / "quality" / "dq_report.csv", index=False)
    if QUARANTINE:
        q = pd.concat(QUARANTINE, ignore_index=True)
        q.to_csv(ROOT / "data" / "quality" / "quarantined_rows.csv", index=False)
    con.close()

    print("\nloaded:")
    for name, df in tables.items():
        print(f"  {name:<26}{len(df):>9,} rows")
    errs = dq[dq.severity == "ERROR"]["rows_affected"].sum() if len(dq) else 0
    print(f"\ndq: {len(dq)} checks, {errs:,} rows with errors quarantined -> data/quality/")
    print(f"db: {db_path}")


if __name__ == "__main__":
    sys.exit(main())
