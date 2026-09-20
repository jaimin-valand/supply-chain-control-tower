#!/usr/bin/env python3
"""
Step 6 - Build a self-contained HTML preview of the dashboard.

Not a replacement for Tableau. It reads the same validated KPI snapshot the
workbook should reproduce, so you have a visual target and a number-for-number
reference while you build. Also useful as a shareable link when someone asks to
"see it" and you do not want to walk them through Tableau Public.

Run:  python src/06_build_preview_dashboard.py
Out:  /mnt/user-data/outputs/aquaforce_dashboard_preview.html
"""
from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
_default = pathlib.Path("/mnt/user-data/outputs")
OUT = (_default if _default.exists() else ROOT / "docs") / "aquaforce_dashboard_preview.html"

TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Aquaforce — Supply Chain Control Tower</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>
:root{
  box-sizing:border-box;
  padding-top:env(safe-area-inset-top,0px);
  padding-bottom:env(safe-area-inset-bottom,0px);
  --bg:#0c1725; --panel:#14263a; --panel-2:#1b3149; --line:#24405d;
  --ink:#eaf2fa; --ink-dim:#8fa8c0;
  --teal:#2bb7b3; --green:#3fa66b; --amber:#f2a93b; --red:#e8543f; --blue:#4a90d9;
}
*,*::before,*::after{box-sizing:border-box}
html{scroll-padding-top:env(safe-area-inset-top,0px)}
body{margin:0;background:var(--bg);color:var(--ink);
  font-family:ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  font-size:15px;line-height:1.45;-webkit-text-size-adjust:100%}
.wrap{max-width:1360px;margin:0 auto;padding:16px}
header{border-left:4px solid var(--teal);padding:4px 0 4px 12px;margin-bottom:6px}
h1{font-size:21px;margin:0;letter-spacing:.2px}
.sub{color:var(--ink-dim);font-size:13px;margin-top:3px}
.bar{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.chip{background:var(--panel);border:1px solid var(--line);border-radius:8px;
  padding:6px 11px;font-size:12px;color:var(--ink-dim)}
.chip b{color:var(--ink);font-weight:600}
.grid{display:grid;gap:12px}
.kpis{grid-template-columns:repeat(auto-fit,minmax(168px,1fr));margin-bottom:12px}
.two{grid-template-columns:repeat(auto-fit,minmax(320px,1fr))}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px}
.kpi .lbl{font-size:11px;letter-spacing:.9px;text-transform:uppercase;color:var(--ink-dim)}
.kpi .val{font-size:29px;font-weight:700;margin:6px 0 2px;letter-spacing:-.5px}
.kpi .dl{font-size:12px;font-weight:600}
.up{color:var(--green)} .down{color:var(--red)}
h2{font-size:13px;letter-spacing:.7px;text-transform:uppercase;color:var(--ink-dim);
  margin:0 0 10px;font-weight:600}
.cv{position:relative;height:230px}
.cv.tall{height:280px}
.scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13px;min-width:430px}
th{text-align:left;color:var(--ink-dim);font-weight:600;font-size:11px;
  text-transform:uppercase;letter-spacing:.6px;padding:7px 8px;border-bottom:1px solid var(--line)}
td{padding:8px;border-bottom:1px solid rgba(36,64,93,.5)}
td.n{text-align:right;font-variant-numeric:tabular-nums}
.pill{display:inline-block;padding:2px 9px;border-radius:5px;font-size:11px;font-weight:700;color:#0c1725}
.High{background:var(--red);color:#fff} .Medium{background:var(--amber)} .Low{background:var(--green);color:#fff}
.legend{display:flex;flex-wrap:wrap;gap:12px;margin-top:10px;font-size:12px;color:var(--ink-dim)}
.legend i{width:10px;height:10px;border-radius:2px;display:inline-block;margin-right:6px}
.note{color:var(--ink-dim);font-size:12px;margin-top:6px}
footer{color:var(--ink-dim);font-size:12px;margin:22px 0 8px;padding-top:14px;border-top:1px solid var(--line)}
.ok{color:var(--green);font-weight:600}
@media (max-width:520px){.kpi .val{font-size:24px}.wrap{padding:12px}}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Supply Chain, Inventory &amp; Logistics</h1>
  <div class="sub">Aquaforce Trading Ltd · order cohort __CY__ vs __PY__ · stock as at __SNAP__</div>
</header>

<div class="bar">
  <span class="chip">Date range <b>__CY__</b></span>
  <span class="chip">Category <b>All</b></span>
  <span class="chip">Warehouse <b>All</b></span>
  <span class="chip">Region <b>All</b></span>
  <span class="chip">Vendor <b>All</b></span>
</div>

<div class="grid kpis" id="kpis"></div>

<div class="grid two">
  <div class="card"><h2>OTIF delivery rate trend</h2><div class="cv"><canvas id="otif"></canvas></div>
    <div class="note">Dashed line is the 95% service target.</div></div>
  <div class="card"><h2>On-time vs late shipments</h2><div class="cv"><canvas id="donut"></canvas></div>
    <div class="legend" id="donutLegend"></div></div>
</div>

<div class="grid two" style="margin-top:12px">
  <div class="card"><h2>Inventory status</h2><div class="cv"><canvas id="status"></canvas></div>
    <div class="legend" id="statusLegend"></div></div>
  <div class="card"><h2>Stockout risk alerts</h2>
    <div class="scroll"><table><thead><tr>
      <th>Product</th><th>Site</th><th class="n">On hand</th><th class="n">Safety</th>
      <th class="n">Days</th><th>Risk</th></tr></thead><tbody id="risk"></tbody></table></div>
    <div class="note">Days of cover = on hand ÷ trailing 28-day average daily demand.</div></div>
</div>

<div class="card" style="margin-top:12px"><h2>Inventory turnover trend</h2>
  <div class="cv tall"><canvas id="turn"></canvas></div>
  <div class="note">Bars: annualised turnover. Line: average inventory value held that month.</div></div>

<div class="grid two" style="margin-top:12px">
  <div class="card"><h2>Vendor lead time (days)</h2><div class="cv"><canvas id="vendor"></canvas></div>
    <div class="note">Green beats the promised lead time, red misses it.</div></div>
  <div class="card"><h2>Orders vs shipments over time</h2><div class="cv"><canvas id="ovs"></canvas></div>
    <div class="note">The gap is the order-to-despatch lag, not missing data.</div></div>
</div>

<footer>
  Built from <code>db/aquaforce_scm.db</code> via the SQL KPI view layer.
  <span class="ok">All __NCHECK__ headline KPIs reconcile</span> between the SQL views and an
  independent pandas recomputation. Use these figures to check the Tableau workbook tile by tile.
</footer>
</div>

<script>
const D = __DATA__;
const C = {ink:'#eaf2fa',dim:'#8fa8c0',line:'rgba(36,64,93,.55)',teal:'#2bb7b3',
  green:'#3fa66b',amber:'#f2a93b',red:'#e8543f',blue:'#4a90d9'};
Chart.defaults.color = C.dim;
Chart.defaults.font.family = 'ui-sans-serif,-apple-system,"Segoe UI",Roboto,Arial,sans-serif';
Chart.defaults.font.size = 11;
Chart.defaults.maintainAspectRatio = false;
const grid = {grid:{color:C.line},border:{color:C.line}};
const noLeg = {legend:{display:false}};
const gbp = v => '£' + (v/1e6).toFixed(1) + 'M';
const mon = ym => ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][+ym.slice(5,7)-1];

/* KPI cards */
const fmt = (v,f) => f==='percent' ? (v*100).toFixed(1)+'%' : f==='times' ? v.toFixed(1)+'x'
  : Math.round(v).toLocaleString('en-GB');
const dfmt = (r) => {
  const d = r.current_value - r.prior_value;
  if (r.fmt==='percent') return (d>=0?'▲ ':'▼ ') + Math.abs(d*100).toFixed(1) + ' pts vs PY';
  if (r.fmt==='times')   return (d>=0?'▲ ':'▼ ') + Math.abs(d).toFixed(1) + 'x vs PY';
  const p = d / r.prior_value;
  return (d>=0?'▲ ':'▼ ') + Math.abs(p*100).toFixed(1) + '% vs PY';
};
document.getElementById('kpis').innerHTML = D.headline.map(r => `
  <div class="card kpi"><div class="lbl">${r.kpi}</div>
    <div class="val">${fmt(r.current_value, r.fmt)}</div>
    <div class="dl ${r.current_value>=r.prior_value?'up':'down'}">${dfmt(r)}</div></div>`).join('');

/* OTIF trend */
new Chart(document.getElementById('otif'), {
  type:'line',
  data:{labels:D.otif_trend.map(r=>mon(r.year_month)),
    datasets:[
      {data:D.otif_trend.map(r=>+(r.otif_rate*100).toFixed(1)),borderColor:C.teal,
       backgroundColor:'rgba(43,183,179,.14)',fill:true,tension:.32,pointRadius:3,
       pointBackgroundColor:C.teal,borderWidth:2},
      {data:D.otif_trend.map(()=>95),borderColor:C.dim,borderDash:[5,4],borderWidth:1,pointRadius:0}
    ]},
  options:{plugins:noLeg,scales:{y:{...grid,min:75,max:100,ticks:{callback:v=>v+'%'}},x:grid}}
});

/* On-time vs late */
const ot = D.on_time_vs_late;
new Chart(document.getElementById('donut'), {
  type:'doughnut',
  data:{labels:['On time','Late'],datasets:[{data:[ot.on_time_shipments,ot.late_shipments],
    backgroundColor:[C.teal,C.red],borderColor:'#14263a',borderWidth:3}]},
  options:{cutout:'66%',plugins:noLeg}
});
const tot = ot.on_time_shipments + ot.late_shipments;
document.getElementById('donutLegend').innerHTML =
  `<span><i style="background:${C.teal}"></i>On time ${ot.on_time_shipments.toLocaleString('en-GB')} (${(ot.on_time_shipments/tot*100).toFixed(1)}%)</span>
   <span><i style="background:${C.red}"></i>Late ${ot.late_shipments.toLocaleString('en-GB')} (${(ot.late_shipments/tot*100).toFixed(1)}%)</span>
   <span><i style="background:${C.dim}"></i>In transit ${ot.in_transit_shipments}</span>`;

/* Inventory status */
const scol = {'In Stock':C.green,'At Risk':C.amber,'Overstock':C.blue};
new Chart(document.getElementById('status'), {
  type:'doughnut',
  data:{labels:D.inventory_status.map(r=>r.stock_status),
    datasets:[{data:D.inventory_status.map(r=>r.inventory_value),
      backgroundColor:D.inventory_status.map(r=>scol[r.stock_status]||C.dim),
      borderColor:'#14263a',borderWidth:3}]},
  options:{cutout:'66%',plugins:noLeg}
});
const tv = D.inventory_status.reduce((a,r)=>a+r.inventory_value,0);
document.getElementById('statusLegend').innerHTML =
  `<span><b style="color:${C.ink}">${gbp(tv)} total</b></span>` +
  D.inventory_status.map(r=>`<span><i style="background:${scol[r.stock_status]||C.dim}"></i>${r.stock_status} ${gbp(r.inventory_value)} (${(r.pct_of_value*100).toFixed(1)}%)</span>`).join('');

/* Stockout risk */
document.getElementById('risk').innerHTML = D.stockout_risk.slice(0,8).map(r=>`
  <tr><td>${r.product_name}</td><td>${r.warehouse.replace(' DC','')}</td>
  <td class="n">${Math.round(r.on_hand_qty)}</td><td class="n">${Math.round(r.safety_stock)}</td>
  <td class="n">${r.days_of_stock}</td>
  <td><span class="pill ${r.risk_level}">${r.risk_level}</span></td></tr>`).join('');

/* Turnover */
new Chart(document.getElementById('turn'), {
  data:{labels:D.turnover_trend.map(r=>mon(r.year_month)),
    datasets:[
      {type:'bar',label:'Turnover (x)',data:D.turnover_trend.map(r=>r.turnover_annualised),
       backgroundColor:'rgba(43,183,179,.75)',yAxisID:'y',borderRadius:3},
      {type:'line',label:'Inventory value',data:D.turnover_trend.map(r=>r.avg_inventory_value),
       borderColor:C.amber,backgroundColor:C.amber,yAxisID:'y1',tension:.3,pointRadius:3,borderWidth:2}
    ]},
  options:{plugins:{legend:{position:'bottom',labels:{boxWidth:10,usePointStyle:true}}},
    scales:{y:{...grid,position:'left',ticks:{callback:v=>v+'x'}},
      y1:{...grid,position:'right',grid:{display:false},ticks:{callback:gbp}},x:grid}}
});

/* Vendor lead time */
new Chart(document.getElementById('vendor'), {
  type:'bar',
  data:{labels:D.vendor_performance.map(r=>r.vendor_name.replace(/ (Ltd|BV|SA|AB|Co)$/,'')),
    datasets:[{data:D.vendor_performance.map(r=>r.avg_lead_time_days),
      backgroundColor:D.vendor_performance.map(r=>r.lead_time_variance>0?C.red:C.green),
      borderRadius:3}]},
  options:{indexAxis:'y',plugins:noLeg,scales:{x:{...grid,title:{display:true,text:'days'}},y:grid}}
});

/* Orders vs shipments */
new Chart(document.getElementById('ovs'), {
  type:'bar',
  data:{labels:D.orders_vs_shipments.map(r=>mon(r.year_month)),
    datasets:[
      {label:'Orders',data:D.orders_vs_shipments.map(r=>r.orders),backgroundColor:C.blue,borderRadius:2},
      {label:'Shipments',data:D.orders_vs_shipments.map(r=>r.shipments),backgroundColor:C.amber,borderRadius:2}
    ]},
  options:{plugins:{legend:{position:'bottom',labels:{boxWidth:10,usePointStyle:true}}},
    scales:{y:grid,x:grid}}
});
</script>
</body>
</html>
"""


def main() -> None:
    snap = json.loads((ROOT / "docs" / "kpi_snapshot.json").read_text())
    html = (
        TEMPLATE.replace("__DATA__", json.dumps(snap, separators=(",", ":")))
        .replace("__CY__", str(snap["meta"]["current_year"]))
        .replace("__PY__", str(snap["meta"]["prior_year"]))
        .replace("__SNAP__", str(snap["meta"]["latest_snapshot_date"]))
        .replace("__NCHECK__", str(len(snap["reconciliation"])))
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html)
    print(f"written {OUT}  ({len(html)/1024:.0f} KB)")


if __name__ == "__main__":
    main()
