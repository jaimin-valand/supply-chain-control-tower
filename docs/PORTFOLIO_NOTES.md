# Portfolio notes

## What each feature is evidence of

Every item from the reference layout is present, plus the things that turn a
picture into a project.

| Claim | Where it lives | What to point at |
|---|---|---|
| Multi-fact table modelling | `src/02_build_warehouse.py`, `tableau/BUILD_GUIDE.md` §1 | Three facts at three grains — order lines, despatch lines, nightly snapshots — sharing four conformed dimensions. Explain why flattening breaks inventory. |
| ETL pipelines | `src/02_build_warehouse.py` | Extract → conform → derive → validate → load, driven by config not code changes. |
| Data governance | `config/schema_contract.yml`, `data/quality/dq_report.csv` | A published contract, a DQ log every run, quarantine rather than silent drops. |
| SQL | `sql/02_views_kpis.sql` | 15 views, CTEs, window-free aggregation, a reporting period derived from the data. |
| Advanced calculations | `tableau/CALCULATED_FIELDS.md` §4 | LOD expressions for non-additive snapshot measures — the part most candidates get wrong. |
| Threshold-based conditional formatting | §4 Risk Level (Dynamic) | Thresholds come from a parameter, so the rule is visible and adjustable, not buried. |
| Custom tooltips | §8 | Tooltips state the denominator and whether the target was met. |
| Dynamic slicers and parameters | §1 | Reporting year, risk threshold, top-N vendors, measure switch. |
| Python | `src/01` to `src/06` | Simulation, ETL, reconciliation harness, export, HTML build. |
| Testing mindset (useful for the ISTQB track) | `src/03`, `src/04` | Every KPI recomputed independently and asserted; a regression test for schema change. |

## Interview questions this is built to survive

**"Why is inventory value not just a SUM?"**
It is a snapshot measure. Summing 730 nightly positions gives a number with no
physical meaning. Point-in-time tiles filter to the latest snapshot via a FIXED
LOD; period tiles divide total value by the count of distinct snapshot dates.
Both patterns are in `CALCULATED_FIELDS.md` §4.

**"What happens to a shipment that hasn't arrived yet?"**
Its OTIF flag is null, not zero. It is excluded from the rate rather than
counted as late. The policy is a config value
(`rules.open_shipment_policy`) so it can be switched to `count_as_late` if the
business wants the stricter reading — and the dashboard changes with it, without
edits to the workbook.

**"An order placed on 30 December arrives on 3 January. Which year is it in?"**
The order cohort — December. Measuring service on despatch date invents a
phantom reporting year the first time a shipment crosses year end, which is
exactly the bug the first build of this had. `v_reporting_period` takes the
calendar from the order book for that reason.

**"How do you know the dashboard is right?"**
`src/03_build_marts_and_validate.py` recomputes all five headline KPIs in pandas
and asserts they match the SQL views. `tableau/reference/` holds the expected
answer for every tile, so any gap is a workbook error, not a data error.

**"What if the data changes?"**
`src/04_dataset_swap_test.py`. It rebuilds the source as a different system —
every column renamed, US date format, five columns deleted including the
requested delivery date and the whole supplier master — and runs the same ETL
and views. Same table names, same calculations, workbook untouched. It also
shows honestly where a derived field changes a measure's meaning.

**"What would you do differently at scale?"**
SQLite is right for a portfolio piece. At Aquaforce volumes the same model goes
to BigQuery or Postgres unchanged — the views are standard SQL with two SQLite
date functions to swap. The derivation layer becomes dbt models, and the DQ
checks become dbt tests.

## Before you publish

Paste me your actual Aquaforce bullets from the CV and I will line the wording
up: same verbs, same metrics, same scope, so the dashboard reads as the artefact
behind the bullet rather than a separate project. Two specific things worth
checking:

1. If a bullet quotes a number (a % improvement, a cost saving, a volume), the
   config should be tuned so the dashboard produces a number in that range.
   `config/business_config.yml` controls all of it — order volume, growth,
   service rates, lead times, stock cover.
2. If Aquaforce was distribution rather than water products, swap the twelve
   items in the config for the real categories. Nothing downstream changes.

## Suggested titles

- Tableau Public: *Supply Chain Control Tower — OTIF, Inventory & Vendor Performance*
- GitHub repo: `supply-chain-control-tower`
- LinkedIn featured line: end-to-end, not just the picture — Python ETL, SQL
  warehouse, governed KPI layer, Tableau front end, with a schema contract that
  survives a source system change.
