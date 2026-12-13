# Aquaforce Supply Chain Control Tower

End-to-end supply chain analytics: source extracts → Python ETL → SQL warehouse
→ governed KPI layer → Tableau dashboard. Built so the dashboard keeps answering
correctly when the underlying dataset is replaced.

Covers OTIF delivery performance, fill rate, inventory turnover, stockout risk,
safety stock breaches and vendor lead-time performance across five UK
distribution centres, twelve product lines and six suppliers, over two years.

---

## Run it

```bash
pip install -r requirements.txt

python src/01_generate_source_data.py          # raw ERP/WMS extracts
python src/02_build_warehouse.py               # ETL -> SQLite star schema
python src/03_build_marts_and_validate.py      # KPI views + reconciliation
python src/04_dataset_swap_test.py             # proof the model survives a new source
python src/05_export_for_tableau.py            # CSV extracts for the workbook
python src/06_build_preview_dashboard.py       # HTML preview of the dashboard
```

Or run everything in one go with `./run_all.sh` (macOS/Linux) or `run_all.bat` (Windows).

Step 6 writes `docs/aquaforce_dashboard_preview.html`, a self-contained preview you can open in
any browser to see the dashboard and check numbers before building it in Tableau.

Then open `tableau/BUILD_GUIDE.md` and build the workbook on
`tableau/extracts/`.

---

## Architecture

```
data/raw/            ERP purchase orders, WMS despatch log, nightly stock
                     snapshot, three master files. Deliberately messy: mixed
                     date formats, duplicate exports, missing costs, open
                     shipments with no delivery date.
        │
        ▼  src/02_build_warehouse.py
config/mappings/     source column  ->  canonical name
config/schema_contract.yml   the fixed interface the dashboard depends on
        │
        ▼
db/aquaforce_scm.db  star schema: 4 dimensions, 3 fact tables
        │
        ▼  sql/02_views_kpis.sql
15 KPI views         one per dashboard tile, all business rules in one place
        │
        ▼
tableau/extracts/    what the workbook reads
tableau/reference/   what each tile should show, so you can check your work
```

### Why a star schema and not one wide table

Three facts at three different grains: order lines, despatch lines, nightly
stock positions. Flattening them into one table either duplicates inventory rows
against shipments (inflating every stock number) or forces you to pick one grain
and lose the others. Conformed dimensions keep all three answerable in the same
dashboard, with the same filters. Tableau's relationship model handles this
natively — the setup is in the build guide.

### The non-additive problem, and where it is solved

Inventory value is a snapshot measure. `SUM` across 730 nights is meaningless.
The ETL keeps the daily grain, the views expose both a point-in-time set
(`v_inventory_latest`) and a period-average pattern
(`SUM(value)/COUNTD(date)`), and the Tableau calculations use the right one per
tile. This is the single most common way a supply chain dashboard quietly lies.

---

## Swapping the dataset

This is the part the whole design exists for. Three files decide everything:

| File | What it does |
|---|---|
| `config/schema_contract.yml` | The canonical field names, types and business rules. Tableau only ever sees these. |
| `config/mappings/*.yml` | Points source columns at canonical names. One file per source system. |
| `sql/02_views_kpis.sql` | All KPI logic. No calculation lives in the workbook that is not also here. |

To run the dashboard on a different dataset:

1. Copy `config/mappings/aquaforce_erp_wms.yml`, point the paths at the new files
   and change the right-hand side of each mapping.
2. Delete any line the new source does not have. The ETL derives it or applies
   the documented default, and logs what it did.
3. `python src/02_build_warehouse.py --mapping config/mappings/your_source.yml --db db/your.db`
4. Repoint the Tableau data source. No sheet, calculation or filter changes.

`src/04_dataset_swap_test.py` proves it: it rebuilds the raw files as a different
system — every column renamed, US date format, and five columns deleted including
the requested delivery date, safety stock, unit cost and the whole supplier
master — then runs the same ETL and the same views and prints both KPI sets.

One honest caveat that comes out of that test: when the new source has no
customer-requested delivery date, the ETL derives the due date as order date plus
the vendor's promised lead time. That is a stricter clock, so OTIF reads lower.
The dashboard is not wrong; it is reporting the promise the data can support.
The data-quality log tells you which fields were derived, every run.

### Fitting a real public dataset

The model expects orders, shipments and stock snapshots. Public sets that map
onto it with only a mapping file:

| Dataset | Where | Notes |
|---|---|---|
| DataCo Smart Supply Chain | Kaggle | Orders and shipments with scheduled vs real shipping days. Map `Days for shipping (real)` → derived lead time, `Late_delivery_risk` → on-time. No stock snapshots, so the inventory tiles need the generator or a synthetic snapshot. |
| SMART Supply Chain for Big Data Analysis | Mendeley Data | Order, shipment, customer and product tables. Closest fit to the full model. |
| "Just In Time" supply chain case study | DataCamp Workspace | `orders_and_shipments.csv` plus `inventory.csv` and `fulfillment.csv` — has a genuine warehouse inventory column, so every tile populates. |

Download to `data/raw_external/`, write the mapping, run step 2. Nothing else
changes.

---

## Data quality

Every run writes `data/quality/dq_report.csv` and quarantines bad rows to
`data/quality/quarantined_rows.csv` rather than dropping them silently. Checks:

- nulls in required keys
- duplicate shipment references from repeated exports
- orphan shipments with no matching order line
- despatch dated before the order
- negative quantities
- missing unit costs, back-filled from the product master
- open shipments, excluded from service rates under a stated policy
- fields the source did not supply, and what was derived instead

---

## KPI definitions

| KPI | Definition | Note |
|---|---|---|
| OTIF | delivered on or before the requested date **and** complete, ÷ delivered lines | In-transit lines excluded, not counted as late |
| Fill rate | quantity shipped ÷ quantity ordered | Quantity based, not line based |
| Inventory turnover | COGS ÷ average daily inventory value | Average = total value ÷ distinct snapshot dates |
| Days of stock | on hand ÷ trailing 28-day average daily demand | 999 when demand is zero |
| Stockout risk | High ≤ 3 days cover, Medium ≤ 10, else Low | Thresholds in `schema_contract.yml` |
| Safety stock | z(1.65) × demand σ × √(lead time + review period) | 95% service level |
| Vendor lead time | mean days from order to delivery | Compared against the promised lead time |

Service KPIs are measured on the **order cohort**: an order placed in December is
judged in December even if it lands in January. The alternative (despatch date)
creates a phantom reporting year the first time a shipment crosses year end.

---

## Layout

```
config/    business_config.yml, schema_contract.yml, mappings/
src/       01 generate · 02 etl · 03 views+validate · 04 swap test · 05 export
sql/       02_views_kpis.sql
db/        aquaforce_scm.db
data/      raw/, raw_alt/, quality/
tableau/   extracts/, reference/, BUILD_GUIDE.md, CALCULATED_FIELDS.md, DATA_DICTIONARY.md
docs/      kpi_snapshot.json, PORTFOLIO_NOTES.md
```
