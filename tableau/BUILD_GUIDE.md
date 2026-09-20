# Building the workbook — sheet by sheet

Target: the eleven tiles in the reference layout, nothing dropped. Each section
names the sheet, the marks, the fields and the reference CSV that tells you the
right answer.

Budget roughly 4–6 hours for a first build. Do the data source properly first —
almost every "Tableau is giving me the wrong number" problem is a relationship
problem.

---

## Step 1 — Data source

Connect to **Text file** → `tableau/extracts/fact_orders.csv`, then drag the rest
onto the canvas and build **relationships** (the noodle), not joins. Joins will
duplicate your inventory rows against shipments and every value will inflate.

```
                    dim_date (date_key)
                         |
   dim_product ── fact_orders ── dim_location
        |    \         |              |    \
        |     ── fact_shipments ──────      \
        |              |                     \
        └──── fact_inventory_snapshots ───────
                       |
                  dim_vendor
```

| Relationship | Link |
|---|---|
| fact_orders → dim_product | `product_key = product_key` |
| fact_orders → dim_location | `location_key = location_key` |
| fact_orders → dim_vendor | `vendor_key = vendor_key` |
| fact_orders → dim_date | `order_date_key = date_key` |
| fact_shipments → dim_product / dim_location / dim_vendor | same keys |
| fact_shipments → dim_date | `ship_date_key = date_key` |
| fact_inventory_snapshots → dim_product / dim_location | same keys |
| fact_inventory_snapshots → dim_date | `snapshot_date_key = date_key` |

Set every relationship's performance options to **Many-to-one** and
**All records match** for the dimension side. Tableau then keeps each fact at
its own grain — that is the whole point of the multi-fact model and it is what
lets one dashboard carry orders, shipments and stock together.

Then extract it: Data → Extract → Compute calculations now. Saves the .hyper
inside the packaged workbook so it runs on Tableau Public.

> On Tableau 2020.1 or older there are no relationships. Use three data sources
> that each join their fact to the dimension CSVs, and blend on Product and
> Location for the cross-fact tiles. Note the version in your README if you go
> this route — it is a reasonable thing to be asked about.

---

## Step 2 — Sheets

### 2.1 `KPI_Cards` (five cards)

- Marks: Text. Rows/Columns empty.
- Drop `KPI Label — OTIF` on Text, `KPI Delta Label — OTIF` underneath, colour
  the delta by `KPI Delta Colour`.
- Duplicate four times for Total Orders, Total Shipments, Fill Rate, Inventory
  Turnover. Title each sheet with the KPI name in small caps.
- Layout them as five separate sheets side by side on the dashboard, or one
  sheet with Measure Names on Columns if you prefer a single object.
- **Check:** `tableau/reference/v_kpi_headline.csv`

### 2.2 `OTIF_Trend`

- Columns: `Order Month` (continuous, month). Rows: `OTIF Rate`.
- Marks: Line, with Circle on a dual axis for the points, synchronised.
- Reference line: `OTIF Target` as a dashed constant at 95%.
- Label the last point only: Label → Marks to Label → Most Recent.
- Axis fixed 0.6–1.0 so the variation is readable.
- **Check:** `tableau/reference/v_otif_trend.csv`

### 2.3 `OnTime_vs_Late` (donut)

- Two measures: `On-Time Rate` shown as counts — use `SUM([On Time Flag])` and
  `[Late Shipments]` via Measure Names/Measure Values on Colour.
- Marks: Pie, size up, then dual-axis a second Circle mark coloured white on top
  to punch the hole. Synchronise, remove headers.
- Centre text: `COUNTD([Shipment Id])` + "Shipments".
- **Check:** `tableau/reference/v_on_time_vs_late.csv`

### 2.4 `Inventory_Status` (donut)

- Filter: `Is Latest Snapshot` = True. This is the one people forget, and
  without it the value is 730× too big.
- Colour: `Stock Cover Status`. Angle: `Inventory Value (Latest)`.
- Centre text: total inventory value, formatted £ millions.
- **Check:** `tableau/reference/v_inventory_status.csv`

### 2.5 `Stockout_Risk_Alerts` (table)

- Filter: `Is Latest Snapshot` = True, and `Avg Daily Demand` > 0.
- Rows: `Product Name`, `Warehouse`. Columns: Measure Names.
- Measures: `Days of Stock`, on-hand units, `Safety Stock`.
- Colour the `Risk Level (Dynamic)` column: High `#E8543F`, Medium `#F2A93B`,
  Low `#3FA66B`. Use Marks → Square with white text for the block look.
- Sort ascending by `Days of Stock`, limit to the worst 10 with a Top filter.
- **Check:** `tableau/reference/v_stockout_risk.csv`

### 2.6 `Inventory_Turnover_Trend` (combo)

- Columns: month. Rows: `Inventory Turnover (Annualised)` as Bar, second axis
  `Avg Daily Inventory Value` as Line with a diamond mark. Dual axis, do **not**
  synchronise.
- **Check:** `tableau/reference/v_inventory_turnover_trend.csv`

### 2.7 `Vendor_Lead_Time` (bar)

- Rows: `Vendor Name`. Columns: `Avg Lead Time (Days)`.
- Add `Top N Vendor Filter` to Filters, keep True.
- Colour by `Lead Time vs Promise` on a diverging red/green ramp centred at 0,
  so a vendor beating its promise reads green without anyone explaining it.
- Label the bar ends with the value. Sort ascending.
- **Check:** `tableau/reference/v_vendor_performance.csv`

### 2.8 `Orders_vs_Shipments` (side-by-side bars)

- Columns: month. Rows: `Total Orders` and `Total Shipments` as Measure Values.
- Marks: Bar, side-by-side via Measure Names on Columns inside the month.
- This tile is where the order-to-despatch lag shows up. Expect shipments to
  trail orders slightly in December and catch up in January.
- **Check:** `tableau/reference/v_orders_vs_shipments.csv`

### 2.9 `Category_Scorecard` and `Warehouse_Scorecard` (drill-downs)

Highlight tables: rows = category or warehouse, columns = OTIF, fill rate, lead
time, shipments. Colour by OTIF against target. These are what make the dashboard
answer follow-up questions instead of just looking good.
**Check:** `v_category_scorecard.csv`, `v_warehouse_scorecard.csv`.

---

## Step 3 — Dashboard assembly

Size: 1400 × 2000 fixed (or Automatic with tiled containers if you want it to
breathe on a laptop).

```
┌──────────────────────────────────────────────────────────────┐
│ Title bar: Supply Chain, Inventory & Logistics               │
├──────────────────────────────────────────────────────────────┤
│ Filters: Date Range | Category | Warehouse | Region | Vendor │
├──────────────────────────────────────────────────────────────┤
│ OTIF │ Orders │ Shipments │ Fill Rate │ Turnover   (5 cards) │
├───────────────────────────────┬──────────────────────────────┤
│ OTIF trend                    │ On-time vs late donut        │
├───────────┬───────────────────┼──────────────────────────────┤
│ Inventory │ Stockout risk     │ Turnover trend               │
│ status    │ alerts            │                              │
├───────────┴───────────────────┼──────────────────────────────┤
│ Vendor lead time              │ Orders vs shipments          │
└───────────────────────────────┴──────────────────────────────┘
```

**Filters.** Add `Order Date` as a Range of Dates, plus `Category`, `Warehouse`,
`Region`, `Vendor Name` as multi-select dropdowns. Right-click each →
Apply to Worksheets → **All Using This Data Source**. Show the parameters
`p_Reporting Year` and `p_Risk Threshold Days` next to them.

**Actions.**
1. Filter action: clicking a vendor bar filters the OTIF trend and the
   orders-vs-shipments tile to that vendor. Run on Select, clear on deselect.
2. Filter action: clicking a slice of the inventory donut filters the stockout
   table to that status.
3. Highlight action on Category across all sheets.
4. URL action on the stockout table row → nothing external needed; use it to
   open a detail sheet in a floating container instead.

**Colour.** One accent (teal `#1FA2A6`), one alert (red `#E8543F`), one warning
(amber `#F2A93B`), one positive (green `#3FA66B`), neutral greys for everything
else. Dark background `#0E1C2B` with `#16283C` cards if you want the look of the
reference image.

---

## Step 4 — Validate before you publish

Run through this list. It takes ten minutes and it is the difference between a
dashboard that survives a question and one that does not.

- [ ] Remove all filters. Does `OTIF Rate` equal the value in `v_kpi_headline.csv`?
- [ ] Filter to one warehouse. Do the five cards still agree with
      `v_warehouse_scorecard.csv` for that site?
- [ ] Does total inventory value stay in the £ millions when you change the date
      filter? If it jumps to hundreds of millions, the `Is Latest Snapshot`
      filter is missing somewhere.
- [ ] Set `p_Risk Threshold Days` to 7. Does the High count grow?
- [ ] Filter to a single vendor with few shipments. Any division-by-zero showing
      as `∞` or `NaN`? Wrap the measure in `ZN()` or `IIF(SUM([Is Delivered])>0, ...)`.
- [ ] Does the December→January order/shipment lag look sensible rather than
      like a data gap?
- [ ] Hover every tile. Does the tooltip say something the chart does not?

---

## Step 5 — Publish

Tableau Public: Server → Tableau Public → Save to Tableau Public As. The extract
travels with it, so the link works for a recruiter with no database.

Name it something a hiring manager can search: *Supply Chain Control Tower —
OTIF, Inventory & Vendor Performance*. Put the GitHub repo link in the workbook
description so the ETL and SQL behind it are one click away. That combination —
a live dashboard plus the pipeline that feeds it — is the part most portfolios
are missing.
