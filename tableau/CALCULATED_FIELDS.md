# Tableau calculated fields — copy and paste

Every field below is written against the extracts in `tableau/extracts/`.
Field names in `[square brackets]` are what Tableau shows after it title-cases
the CSV headers (`otif_flag` → `Otif Flag`). Check the names once when you
connect; if yours differ, fix them here first and everything else follows.

Check your numbers against `tableau/reference/*.csv` as you go. Those are the
same calculations run in SQL, so any gap is a mistake in the sheet, not the data.

---

## 1. Parameters (create these first)

| Parameter | Type | Values | Used for |
|---|---|---|---|
| `p_Reporting Year` | Integer | List, from `dim_date.year` (2024, 2025). Default: latest | Every KPI card and its vs-PY delta |
| `p_Risk Threshold Days` | Integer | Range 1–30, step 1, default 3 | Drives the stockout alert table |
| `p_Top N Vendors` | Integer | Range 3–20, default 6 | Vendor lead-time bar |
| `p_Measure Switch` | String | List: `OTIF`, `Fill Rate`, `Lead Time` | One trend sheet, three measures |

---

## 2. Date and period logic

```
// Order Year  — the service cohort. An order placed in December is judged in
// December even if it lands in January, which is how the SQL layer does it.
YEAR([Order Date])
```

```
// Is Current Year
YEAR([Order Date]) = [p_Reporting Year]
```

```
// Is Prior Year
YEAR([Order Date]) = [p_Reporting Year] - 1
```

```
// Order Month
DATETRUNC('month', [Order Date])
```

---

## 3. Service level — OTIF, on-time, in-full, fill rate

`Otif Flag` and `On Time Flag` are **null while a shipment is in transit**, which
is intentional: an undelivered line is not yet late. `SUM()` skips nulls, and
`Is Delivered` is the matching denominator.

```
// OTIF Rate
SUM([Otif Flag]) / SUM([Is Delivered])
```

```
// On-Time Rate
SUM([On Time Flag]) / SUM([Is Delivered])
```

```
// In-Full Rate
AVG([In Full Flag])
```

```
// Fill Rate  — quantity based, not line based
SUM([Qty Shipped]) / SUM([Qty Ordered])
```

```
// Late Shipments
SUM([Is Delivered]) - SUM([On Time Flag])
```

```
// In Transit Shipments
COUNT([Shipment Id]) - SUM([Is Delivered])
```

### Current year vs prior year

Repeat this pair for each KPI. The `IF` inside the aggregate is what lets one
sheet show both years without two data sources.

```
// OTIF CY
SUM(IF [Is Current Year] THEN [Otif Flag] END)
/ SUM(IF [Is Current Year] THEN [Is Delivered] END)
```

```
// OTIF PY
SUM(IF [Is Prior Year] THEN [Otif Flag] END)
/ SUM(IF [Is Prior Year] THEN [Is Delivered] END)
```

```
// OTIF Delta vs PY   (percentage points)
[OTIF CY] - [OTIF PY]
```

```
// Fill Rate CY
SUM(IF [Is Current Year] THEN [Qty Shipped] END)
/ SUM(IF [Is Current Year] THEN [Qty Ordered] END)
```

```
// Total Orders CY
COUNTD(IF [Is Current Year] THEN [Order Id] END)
```

```
// Total Orders PY
COUNTD(IF [Is Prior Year] THEN [Order Id] END)
```

```
// Total Orders Delta %
([Total Orders CY] - [Total Orders PY]) / [Total Orders PY]
```

```
// Total Shipments CY
COUNTD(IF [Is Current Year] THEN [Shipment Id] END)
```

### KPI card labels

```
// KPI Label — OTIF
STR(ROUND([OTIF CY] * 100, 1)) + "%"
```

```
// KPI Delta Label — OTIF
IF [OTIF Delta vs PY] >= 0
THEN "▲ " + STR(ROUND([OTIF Delta vs PY] * 100, 1)) + " pts vs PY"
ELSE "▼ " + STR(ROUND(ABS([OTIF Delta vs PY]) * 100, 1)) + " pts vs PY"
END
```

```
// KPI Delta Colour  — drive the text colour from this
IF [OTIF Delta vs PY] >= 0 THEN "Improving" ELSE "Declining" END
```

---

## 4. Inventory — the non-additive trap

Inventory value is a **snapshot**. Summing it across 730 nights gives a number
that means nothing. Two patterns fix it, and using the right one in the right
place is the whole skill here.

**Pattern A — point in time (stock on hand, risk alerts, status split):**

```
// Latest Snapshot Date
{ FIXED : MAX([Snapshot Date]) }
```

```
// Is Latest Snapshot
[Snapshot Date] = [Latest Snapshot Date]
```

```
// Inventory Value (Latest)
SUM(IF [Is Latest Snapshot] THEN [Inventory Value] END)
```

```
// On Hand Units (Latest)
SUM(IF [Is Latest Snapshot] THEN [On Hand Qty] END)
```

**Pattern B — average over a period (turnover denominators):**

```
// Avg Daily Inventory Value
SUM([Inventory Value]) / COUNTD([Snapshot Date])
```

Do not use `AVG([Inventory Value])` here. That averages row by row, so a site
carrying more SKUs silently gets more weight. Dividing the total by the number
of distinct snapshot dates is exact whatever the grain.

### Turnover

```
// COGS
SUM([Qty Shipped] * [Unit Cost])
```

```
// Inventory Turnover
[COGS] / [Avg Daily Inventory Value]
```

```
// Inventory Turnover (Annualised, for the monthly trend)
([COGS] * 12) / [Avg Daily Inventory Value]
```

> If your Tableau version predates multi-fact relationships (2024.2), it will
> refuse to divide a shipments measure by an inventory measure in one calc. Fix:
> build the workbook with one data source per fact table sharing the dimension
> CSVs, and put the turnover card on a blended sheet linked on Product and
> Location. The `v_inventory_turnover_trend` reference CSV also works as a
> direct source if you want the tile without the blend.

### Cover and risk

```
// Days of Stock (recomputed live rather than read from the column,
// so the tile responds to filters)
SUM(IF [Is Latest Snapshot] THEN [On Hand Qty] END)
/ SUM(IF [Is Latest Snapshot] THEN [Avg Daily Demand] END)
```

```
// Risk Level (Dynamic)  — driven by the parameter, not hard-coded
IF [Days of Stock] <= [p_Risk Threshold Days] THEN "High"
ELSEIF [Days of Stock] <= [p_Risk Threshold Days] * 3 THEN "Medium"
ELSE "Low" END
```

```
// Below Safety Stock
SUM(IF [Is Latest Snapshot] THEN [On Hand Qty] END)
< SUM(IF [Is Latest Snapshot] THEN [Safety Stock] END)
```

```
// Stock Cover Status
IF [Days of Stock] >= 60 THEN "Overstock"
ELSEIF [Days of Stock] <= 14 THEN "At Risk"
ELSE "In Stock" END
```

```
// Units Below Safety  — how short, in units
SUM(IF [Is Latest Snapshot] THEN [Safety Stock] - [On Hand Qty] END)
```

---

## 5. Vendor performance

```
// Avg Lead Time (Days)
AVG(IF [Is Delivered] = 1 THEN [Lead Time Days] END)
```

```
// Lead Time vs Promise
[Avg Lead Time (Days)] - AVG([Promised Lead Time Days])
```

```
// Vendor Rank by Lead Time
RANK([Avg Lead Time (Days)], 'desc')
```

```
// Top N Vendor Filter  — put on Filters, keep True
INDEX() <= [p_Top N Vendors]
```

```
// Vendor Health
IF [OTIF Rate] >= 0.95 AND [Lead Time vs Promise] <= 0 THEN "Meets promise"
ELSEIF [OTIF Rate] >= 0.88 THEN "Watch"
ELSE "Escalate" END
```

---

## 6. Measure switch (one sheet, three measures)

```
// Selected Measure
CASE [p_Measure Switch]
  WHEN "OTIF"      THEN [OTIF Rate]
  WHEN "Fill Rate" THEN [Fill Rate]
  WHEN "Lead Time" THEN [Avg Lead Time (Days)] / 30   // scaled to sit on one axis
END
```

```
// Selected Measure Label
CASE [p_Measure Switch]
  WHEN "Lead Time" THEN STR(ROUND([Avg Lead Time (Days)], 1)) + " days"
  ELSE STR(ROUND([Selected Measure] * 100, 1)) + "%"
END
```

---

## 7. Target lines and variance

```
// OTIF Target      (constant, matches service_targets in business_config.yml)
0.95
```

```
// OTIF vs Target
[OTIF Rate] - [OTIF Target]
```

```
// Target Status
IF [OTIF Rate] >= [OTIF Target] THEN "On target"
ELSEIF [OTIF Rate] >= [OTIF Target] - 0.03 THEN "Close"
ELSE "Below target" END
```

---

## 8. Tooltip text fields

Drop these onto Tooltip so the hover explains the number instead of repeating it.

```
// Tooltip — Service
"Delivered " + STR(SUM([Is Delivered])) + " of " + STR(COUNT([Shipment Id])) + " lines."
+ " On time " + STR(ROUND([On-Time Rate] * 100, 1)) + "%, in full "
+ STR(ROUND([In-Full Rate] * 100, 1)) + "%."
+ IF [OTIF Rate] < [OTIF Target]
  THEN " Below the " + STR(ROUND([OTIF Target] * 100)) + "% target."
  ELSE " Target met." END
```

```
// Tooltip — Stock Risk
STR(ROUND([Days of Stock], 0)) + " days of cover at current demand ("
+ STR(ROUND(SUM(IF [Is Latest Snapshot] THEN [Avg Daily Demand] END), 1))
+ " units/day). Safety stock "
+ STR(SUM(IF [Is Latest Snapshot] THEN [Safety Stock] END)) + " units."
```

```
// Tooltip — Vendor
ATTR([Vendor Name]) + " promises " + STR(AVG([Promised Lead Time Days]))
+ " days and is running at " + STR(ROUND([Avg Lead Time (Days)], 1)) + "."
+ " OTIF " + STR(ROUND([OTIF Rate] * 100, 1)) + "% over "
+ STR(COUNTD([Shipment Id])) + " shipments."
```

---

## 9. Number formatting

| Field | Format |
|---|---|
| OTIF, Fill Rate, On-Time Rate | Percentage, 1 dp |
| Inventory Turnover | Number, 1 dp, suffix `x` |
| Inventory Value | Currency £, 1 dp, display units Millions |
| Days of Stock | Number, 0 dp |
| Lead Time | Number, 1 dp, suffix ` days` |
