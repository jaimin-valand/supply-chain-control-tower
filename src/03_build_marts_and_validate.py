#!/usr/bin/env python3
"""
Step 3 - Create the KPI views and prove the numbers.

Two jobs:
  1. execute sql/02_views_kpis.sql against the warehouse
  2. recompute every headline KPI independently in pandas and assert it matches
     the SQL. If Tableau ever shows a different number, the difference is in
     the workbook, not the data - which is the argument you want to be able to
     make in an interview.

Also writes docs/kpi_snapshot.json, used by the HTML preview dashboard and as
the reference for checking your Tableau sheets.

Run:  python src/03_build_marts_and_validate.py
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOL = 1e-6


def q(con: sqlite3.Connection, sql: str) -> pd.DataFrame:
    return pd.read_sql_query(sql, con)


def check(name: str, sql_value: float, py_value: float, results: list) -> None:
    ok = abs(float(sql_value) - float(py_value)) < max(TOL, abs(float(py_value)) * 1e-9)
    results.append({"kpi": name, "sql": float(sql_value), "python": float(py_value), "match": bool(ok)})
    flag = "ok  " if ok else "FAIL"
    print(f"  {flag} {name:<26} sql={sql_value:,.6f}  python={py_value:,.6f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "db" / "aquaforce_scm.db"))
    ap.add_argument("--sql", default=str(ROOT / "sql" / "02_views_kpis.sql"))
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    con.executescript(pathlib.Path(args.sql).read_text())
    con.commit()
    views = q(con, "SELECT name FROM sqlite_master WHERE type='view' ORDER BY name")["name"].tolist()
    print(f"created {len(views)} views: {', '.join(views)}\n")

    period = q(con, "SELECT * FROM v_reporting_period").iloc[0]
    cy, py = int(period["current_year"]), int(period["prior_year"])
    print(f"reporting year {cy} (vs {py}), latest stock snapshot {period['latest_snapshot_date']}\n")

    # ---- independent recomputation in pandas ------------------------------
    ships = q(con, "SELECT * FROM v_shipments")
    orders = q(con, "SELECT * FROM v_orders")
    inv = q(con, "SELECT * FROM v_inventory")
    head = q(con, "SELECT * FROM v_kpi_headline")

    sc, oc = ships[ships.year == cy], orders[orders.year == cy]
    ic = inv[inv.year == cy]
    results: list[dict] = []
    print("KPI cross-check (SQL view vs independent pandas calculation)")
    check("OTIF rate", head.loc[head.kpi == "OTIF Delivery Rate", "current_value"].iloc[0],
          sc["otif_flag"].mean(), results)
    check("Total orders", head.loc[head.kpi == "Total Orders", "current_value"].iloc[0],
          oc["order_id"].nunique(), results)
    check("Total shipments", head.loc[head.kpi == "Total Shipments", "current_value"].iloc[0],
          sc["shipment_id"].nunique(), results)
    check("Fill rate", head.loc[head.kpi == "Fill Rate", "current_value"].iloc[0],
          sc["qty_shipped"].sum() / sc["qty_ordered"].sum(), results)
    avg_inv = ic.groupby("snapshot_date")["inventory_value"].sum().mean()
    check("Inventory turnover", head.loc[head.kpi == "Inventory Turnover", "current_value"].iloc[0],
          sc["cogs_value"].sum() / avg_inv, results)

    failures = [r for r in results if not r["match"]]
    print(f"\n{len(results) - len(failures)}/{len(results)} KPIs reconcile\n")

    # ---- headline summary -------------------------------------------------
    head["delta"] = head["current_value"] - head["prior_value"]
    head["delta_pct"] = head["delta"] / head["prior_value"]
    print(f"{'KPI':<22}{'Current':>14}{'Prior year':>14}{'Change':>14}")
    for _, r in head.iterrows():
        if r["fmt"] == "percent":
            cur, prv, chg = f"{r.current_value:.1%}", f"{r.prior_value:.1%}", f"{r.delta*100:+.1f} pts"
        elif r["fmt"] == "times":
            cur, prv, chg = f"{r.current_value:.1f}x", f"{r.prior_value:.1f}x", f"{r.delta:+.1f}x"
        else:
            cur, prv, chg = f"{r.current_value:,.0f}", f"{r.prior_value:,.0f}", f"{r.delta_pct:+.1%}"
        print(f"{r.kpi:<22}{cur:>14}{prv:>14}{chg:>14}")

    # ---- tile payloads ----------------------------------------------------
    otif_trend = q(con, f"SELECT * FROM v_otif_trend WHERE year={cy}")
    donut = q(con, f"SELECT * FROM v_on_time_vs_late WHERE year={cy}").iloc[0]
    status = q(con, "SELECT * FROM v_inventory_status")
    risk = q(con, "SELECT * FROM v_stockout_risk LIMIT 12")
    turn = q(con, f"SELECT * FROM v_inventory_turnover_trend WHERE year={cy}")
    vend = q(con, f"SELECT * FROM v_vendor_performance WHERE year={cy} ORDER BY avg_lead_time_days")
    ovs = q(con, f"SELECT * FROM v_orders_vs_shipments WHERE year_month LIKE '{cy}%'")

    print("\nTop stockout risks (latest snapshot)")
    print(risk[["product_name", "warehouse", "on_hand_qty", "safety_stock", "days_of_stock", "risk_level"]]
          .head(8).to_string(index=False))
    print("\nVendor lead time (days)")
    print(vend[["vendor_name", "avg_lead_time_days", "promised_lead_time_days", "lead_time_variance", "otif_rate"]]
          .to_string(index=False))

    snapshot = {
        "meta": {
            "company": "Aquaforce Trading Ltd",
            "currency": "GBP",
            "current_year": cy,
            "prior_year": py,
            "latest_snapshot_date": period["latest_snapshot_date"],
            "reconciled": len(failures) == 0,
        },
        "headline": head.to_dict(orient="records"),
        "otif_trend": otif_trend.to_dict(orient="records"),
        "on_time_vs_late": {k: int(v) for k, v in donut.items() if k != "year"},
        "inventory_status": status.to_dict(orient="records"),
        "stockout_risk": risk.to_dict(orient="records"),
        "turnover_trend": turn.to_dict(orient="records"),
        "vendor_performance": vend.to_dict(orient="records"),
        "orders_vs_shipments": ovs.to_dict(orient="records"),
        "reconciliation": results,
    }
    out = ROOT / "docs" / "kpi_snapshot.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, indent=2, default=str))
    print(f"\nwritten {out}")
    con.close()
    if failures:
        raise SystemExit("KPI reconciliation failed - fix the view before building the dashboard")


if __name__ == "__main__":
    main()
