#!/usr/bin/env python3
"""
Step 1 - Generate raw source-system extracts for Aquaforce Trading Ltd.

These files imitate what actually lands in an operations mailbox / SFTP drop:
ERP purchase orders, WMS despatch records, nightly stock snapshots and three
master-data files. Column names are ugly, dates are strings in mixed formats,
there are blanks and duplicates. The ETL step is what cleans them.

Run:  python src/01_generate_source_data.py
Out:  data/raw/*.csv
"""
from __future__ import annotations

import argparse
import pathlib
from datetime import timedelta
import numpy as np
import pandas as pd
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ----------------------------------------------------------------------------
# demand model
# ----------------------------------------------------------------------------
SEASON_CURVE = {
    # month index 1-12 multipliers
    "summer": [0.78, 0.80, 0.92, 1.06, 1.22, 1.38, 1.42, 1.30, 1.08, 0.92, 0.80, 0.72],
    "winter": [1.30, 1.24, 1.08, 0.94, 0.82, 0.74, 0.72, 0.78, 0.92, 1.06, 1.22, 1.32],
    "flat":   [0.97, 0.96, 1.01, 1.02, 1.03, 1.04, 1.00, 0.98, 1.02, 1.03, 1.01, 0.96],
}
DOW_CURVE = [1.18, 1.10, 1.06, 1.02, 0.94, 0.28, 0.12]  # Mon..Sun
ABC_WEIGHT = {"A": 3.2, "B": 1.6, "C": 0.9}


def load_config(path: pathlib.Path) -> dict:
    with open(path) as fh:
        return yaml.safe_load(fh)


def build_orders(cfg: dict, rng: np.random.Generator) -> pd.DataFrame:
    start = pd.Timestamp(cfg["period"]["start_date"])
    end = pd.Timestamp(cfg["period"]["end_date"])
    days = pd.date_range(start, end, freq="D")
    items = pd.DataFrame(cfg["items"])
    sites = pd.DataFrame(cfg["sites"])

    base = cfg["volume"]["orders_per_working_day"]
    growth = cfg["volume"]["yoy_growth"]
    first_year = start.year

    item_w = items["abc_class"].map(ABC_WEIGHT).to_numpy(dtype=float)
    item_w = item_w / item_w.sum()
    site_w = np.array([0.30, 0.22, 0.20, 0.15, 0.13])[: len(sites)]
    site_w = site_w / site_w.sum()

    rows = []
    order_seq = 0
    for day in days:
        dow_mult = DOW_CURVE[day.weekday()]
        yr_mult = (1 + growth) ** (day.year - first_year)
        lam = base * dow_mult * yr_mult
        n_lines = rng.poisson(lam)
        if n_lines == 0:
            continue

        item_idx = rng.choice(len(items), size=n_lines, p=item_w)
        site_idx = rng.choice(len(sites), size=n_lines, p=site_w)

        for i_ix, s_ix in zip(item_idx, site_idx):
            item = items.iloc[i_ix]
            site = sites.iloc[s_ix]
            season = SEASON_CURVE[item["season"]][day.month - 1]

            # quantity: cheap fast-movers ship in bigger packs
            base_qty = {"A": 24, "B": 10, "C": 40}[item["abc_class"]]
            qty = max(1, int(rng.gamma(shape=3.0, scale=base_qty * season / 3.0)))

            order_seq += 1
            po = f"PO{day.year}{order_seq:06d}"
            # customer requested delivery: promised lead time + handling buffer
            promised = int(
                next(
                    s["promised_lead_time_days"]
                    for s in cfg["suppliers"]
                    if s["supplier_code"] == item["supplier_code"]
                )
            )
            req_days = promised + int(rng.integers(2, 6))
            rows.append(
                {
                    "PO_NUMBER": po,
                    "PO_DATE": day.strftime("%d/%m/%Y"),
                    "ITEM_CODE": item["item_code"],
                    "SITE_CODE": site["site_code"],
                    "SUPPLIER_CODE": item["supplier_code"],
                    "QTY_ORD": qty,
                    "UNIT_PRICE_GBP": round(float(item["unit_price"]) * float(rng.normal(1.0, 0.02)), 2),
                    "REQ_DEL_DATE": (day + timedelta(days=req_days)).strftime("%d/%m/%Y"),
                    "ORDER_STATUS": "OPEN",
                }
            )

    orders = pd.DataFrame(rows)
    return orders


def build_shipments(cfg: dict, orders: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    sup = {s["supplier_code"]: s for s in cfg["suppliers"]}
    on_time_base = cfg["service_targets"]["base_on_time_rate"]
    in_full_base = cfg["service_targets"]["base_in_full_rate"]

    po_date = pd.to_datetime(orders["PO_DATE"], format="%d/%m/%Y")
    req_date = pd.to_datetime(orders["REQ_DEL_DATE"], format="%d/%m/%Y")
    n = len(orders)

    promised = orders["SUPPLIER_CODE"].map(lambda c: sup[c]["promised_lead_time_days"]).to_numpy(float)
    reliability = orders["SUPPLIER_CODE"].map(lambda c: sup[c]["reliability"]).to_numpy(float)

    # lead time: gamma around the promise, worse for unreliable suppliers.
    # slight improvement through time so YoY deltas are positive (a real
    # continuous-improvement story, which is what the CV bullet claims).
    day_index = (po_date - po_date.min()).dt.days.to_numpy(float)
    horizon = max(day_index.max(), 1.0)
    improvement = 1.0 - 0.06 * (day_index / horizon)

    spread = (1.35 - reliability) * 2.2
    actual_lt = rng.gamma(shape=6.0, scale=(promised * spread) / 6.0) * improvement
    actual_lt = np.clip(np.round(actual_lt), 1, None)

    # Q4 congestion + a genuine Feb disruption on the long-haul supplier
    month = po_date.dt.month.to_numpy()
    actual_lt += (month >= 10) * rng.integers(0, 3, n)
    far_east = (orders["SUPPLIER_CODE"] == "SUP-E").to_numpy()
    actual_lt += (far_east & (month == 2)) * rng.integers(3, 9, n)

    despatch_lag = np.clip(np.round(rng.gamma(2.0, 0.8, n)), 0, None)
    despatch = po_date + pd.to_timedelta(despatch_lag, unit="D")
    delivered = po_date + pd.to_timedelta(actual_lt, unit="D")
    delivered = np.maximum(delivered.to_numpy(), despatch.to_numpy())
    delivered = pd.to_datetime(delivered)

    # in-full: short-ships concentrated on stressed items and the tail supplier
    stressed = orders["ITEM_CODE"].isin(cfg["inventory"]["stressed_items"]).to_numpy()
    in_full_p = np.clip(in_full_base + 0.02 * reliability - 0.06 * stressed, 0.5, 0.995)
    is_full = rng.random(n) < in_full_p
    short_frac = rng.uniform(0.35, 0.92, n)
    qty_ship = np.where(is_full, orders["QTY_ORD"].to_numpy(), np.maximum(1, np.floor(orders["QTY_ORD"].to_numpy() * short_frac)))

    # nudge realised on-time toward the configured base without breaking causality
    late = delivered > req_date
    target_late = 1 - on_time_base
    if late.mean() > target_late:
        fix = rng.random(n) < (late.mean() - target_late) / max(late.mean(), 1e-9)
        pull = late & fix
        delivered = pd.to_datetime(np.where(pull, req_date - np.timedelta64(1, "D"), delivered))

    freight = np.round(qty_ship * rng.uniform(0.35, 1.15, n) + rng.uniform(8, 45, n), 2)

    ship = pd.DataFrame(
        {
            "SHIPMENT_REF": [f"SH{i:08d}" for i in range(1, n + 1)],
            "PO_NUMBER": orders["PO_NUMBER"].to_numpy(),
            "ITEM_CODE": orders["ITEM_CODE"].to_numpy(),
            "SITE_CODE": orders["SITE_CODE"].to_numpy(),
            "SUPPLIER_CODE": orders["SUPPLIER_CODE"].to_numpy(),
            "DESPATCH_DT": despatch.dt.strftime("%Y-%m-%d"),
            "DELIVERED_DT": delivered.strftime("%Y-%m-%d"),
            "QTY_SHIP": qty_ship.astype(int),
            "FREIGHT_COST": freight,
            "CARRIER": rng.choice(["Palletways", "DHL Freight", "Own Fleet", "XPO"], n, p=[0.34, 0.26, 0.25, 0.15]),
        }
    )

    # real-world mess: ~1.2% of shipments not yet delivered (open), a few dupes
    open_mask = rng.random(n) < 0.012
    ship.loc[open_mask, "DELIVERED_DT"] = ""
    dupes = ship.sample(frac=0.004, random_state=7)
    ship = pd.concat([ship, dupes], ignore_index=True)
    return ship


def build_inventory(cfg: dict, orders: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Nightly stock snapshot per item/site, simulated from demand + replenishment."""
    items = {i["item_code"]: i for i in cfg["items"]}
    sup = {s["supplier_code"]: s for s in cfg["suppliers"]}
    z = cfg["inventory"]["service_level_z"]
    cover = cfg["inventory"]["target_cover_days"]
    review = cfg["inventory"]["review_period_days"]
    stressed = set(cfg["inventory"]["stressed_items"])

    o = orders.copy()
    o["d"] = pd.to_datetime(o["PO_DATE"], format="%d/%m/%Y")
    daily = (
        o.groupby(["ITEM_CODE", "SITE_CODE", "d"])["QTY_ORD"].sum().rename("demand").reset_index()
    )
    days = pd.date_range(cfg["period"]["start_date"], cfg["period"]["end_date"], freq="D")

    out = []
    for (item_code, site_code), grp in daily.groupby(["ITEM_CODE", "SITE_CODE"]):
        s = grp.set_index("d")["demand"].reindex(days, fill_value=0).astype(float)
        mean_d = max(s.mean(), 0.5)
        sd_d = max(s.std(), 0.5)
        item = items[item_code]
        lt = sup[item["supplier_code"]]["promised_lead_time_days"]

        safety = float(np.ceil(z * sd_d * np.sqrt(lt + review)))
        item_cover = cover
        if item_code in stressed:
            # deliberately under-protected lines - these are what the stockout
            # risk panel is supposed to catch
            safety *= float(cfg["inventory"].get("stressed_safety_factor", 0.4))
            item_cover = float(cfg["inventory"].get("stressed_cover_days", cover))
        target_level = mean_d * item_cover + safety

        on_hand = target_level
        in_transit = 0.0
        pipeline: dict[int, float] = {}
        for t, day in enumerate(days):
            arrive = pipeline.pop(t, 0.0)
            on_hand += arrive
            in_transit -= arrive
            on_hand = max(on_hand - float(s.iloc[t]), 0.0)

            if t % review == 0:
                position = on_hand + in_transit
                if position < target_level:
                    qty = float(np.ceil(target_level - position))
                    eta = t + int(max(1, round(rng.normal(lt, 1.5))))
                    pipeline[eta] = pipeline.get(eta, 0.0) + qty
                    in_transit += qty

            out.append(
                {
                    "SNAP_DT": day.strftime("%Y-%m-%d"),
                    "ITEM_CODE": item_code,
                    "SITE_CODE": site_code,
                    "ON_HAND": int(round(on_hand)),
                    "IN_TRANSIT": int(round(in_transit)),
                    "SAFETY_STOCK": int(safety),
                    "UNIT_COST": round(float(item["unit_cost"]) * float(rng.normal(1.0, 0.01)), 2),
                }
            )
    inv = pd.DataFrame(out)
    # a handful of missing unit costs, as you'd get from a real export
    blank = inv.sample(frac=0.003, random_state=11).index
    inv.loc[blank, "UNIT_COST"] = np.nan
    return inv


def build_masters(cfg: dict) -> dict[str, pd.DataFrame]:
    items = pd.DataFrame(cfg["items"]).rename(
        columns={
            "item_code": "ITEM_CODE",
            "product_name": "ITEM_DESC",
            "category": "CATEGORY",
            "subcategory": "SUB_CATEGORY",
            "unit_cost": "STD_COST",
            "unit_price": "LIST_PRICE",
            "supplier_code": "PRIMARY_SUPPLIER",
            "abc_class": "ABC_CLASS",
        }
    ).drop(columns=["season"])
    sites = pd.DataFrame(cfg["sites"]).rename(
        columns={
            "site_code": "SITE_CODE",
            "warehouse": "SITE_NAME",
            "city": "CITY",
            "region": "REGION",
            "country": "COUNTRY",
            "lat": "LATITUDE",
            "lon": "LONGITUDE",
        }
    )
    sups = pd.DataFrame(cfg["suppliers"]).rename(
        columns={
            "supplier_code": "SUPPLIER_CODE",
            "vendor_name": "SUPPLIER_NAME",
            "tier": "SUPPLIER_TIER",
            "country": "COUNTRY",
            "promised_lead_time_days": "PROMISED_LT_DAYS",
            "reliability": "RELIABILITY_IDX",
        }
    )
    return {"master_items": items, "master_sites": sites, "master_suppliers": sups}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config" / "business_config.yml"))
    ap.add_argument("--out", default=str(ROOT / "data" / "raw"))
    args = ap.parse_args()

    cfg = load_config(pathlib.Path(args.config))
    rng = np.random.default_rng(cfg["seed"])
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    orders = build_orders(cfg, rng)
    shipments = build_shipments(cfg, orders, rng)
    inventory = build_inventory(cfg, orders, rng)
    masters = build_masters(cfg)

    orders.to_csv(out / "erp_purchase_orders.csv", index=False)
    shipments.to_csv(out / "wms_shipments.csv", index=False)
    inventory.to_csv(out / "wms_inventory_snapshot.csv", index=False)
    for name, df in masters.items():
        df.to_csv(out / f"{name}.csv", index=False)

    print(f"orders      {len(orders):>8,}")
    print(f"shipments   {len(shipments):>8,}")
    print(f"inventory   {len(inventory):>8,}")
    for name, df in masters.items():
        print(f"{name:<12}{len(df):>8,}")
    print(f"\nwritten to {out}")


if __name__ == "__main__":
    main()
