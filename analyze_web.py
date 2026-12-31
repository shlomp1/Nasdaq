"""
Browser front end for analyze.py (standard library only).

    python analyze.py --web                 # http://localhost:8081
    python analyze.py screen --web          # open directly on one analysis
    python analyze.py --web --port 9000 --db other.duckdb

The language (EN / HE, Hebrew is right-to-left) is chosen with the switch at the top of
the menu, or with ?lang=he / ?lang=en on any address; the choice is kept in a cookie.
Texts live in analyze_i18n.py; anything without a translation is shown in English.

Every ticker in a result table links to /chart?ticker=XYZ&days=N, opened in a
new tab: candlesticks, close line and volume for the last N trading days in the
database (default 10), the legend below the chart and the daily values under it.

A menu lists every registered analysis. The option form of each analysis is
generated from its argparse definition, so new analyses appear automatically.
Results are shown as a sortable table: green = good, yellow = borderline,
red = bad; `Download CSV` saves the same result. The server only listens on
127.0.0.1 (use --lan to listen on the whole local network; there is no login)
and opens the database read-only for every request.
"""
"""
Browser front end for analyze.py (standard library only).

    python analyze.py --web                 # http://localhost:8081
    python analyze.py screen --web          # open directly on one analysis
    python analyze.py --web --port 9000 --db other.duckdb

The language (EN / HE, Hebrew is right-to-left) is chosen with the switch at the top of
the menu, or with ?lang=he / ?lang=en on any address; the choice is kept in a cookie.
Texts live in analyze_i18n.py; anything without a translation is shown in English.

Every ticker in a result table links to /chart?ticker=XYZ&days=N, opened in a
new tab: candlesticks, close line and volume for the last N trading days in the
database (default 10), the legend below the chart and the daily values under it.

A menu lists every registered analysis. The option form of each analysis is
generated from its argparse definition, so new analyses appear automatically.
Results are shown as a sortable table: green = good, yellow = borderline,
red = bad; `Download CSV` saves the same result. The server only listens on
127.0.0.1 (use --lan to listen on the whole local network; there is no login)
and opens the database read-only for every request.
"""
import argparse
import contextlib
import html
import io
import json
import math
import numbers
import re
import threading
import time
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlparse

import duckdb

import analyze_i18n as i18n
import app_config
from analyze_i18n import T as tr

RUN_LOCK = threading.Lock()   # run_analysis() prints; keep stdout capture per request

PCT_SIGNED = {"growth_pct", "fall_pct", "rise_pct", "net_pct", "ret1", "ret2", "ret3", "ret_5d", "ret_21d", "day_chg",
              "from_high_pct", "from_low_pct", "trend_pct", "vol_chg_pct",
              "rs1", "rs2", "rs3", "dist_high", "max_dd"}
PCT_PLAIN = {"atr_pct", "up_pct", "range_pos_pct"}
MONEY = {"liquidity", "total_value_traded"}
PRICE = {"close_start", "close_turn", "close_last", "close", "first_close", "last_close", "avg_price", "current_price", "period_high", "period_low", "low_prev", "low_recent", "sma_break", "sma_fast", "sma_slow", "sma1", "sma2", "sma3",
         "prev_close"}

CSS = """
:root{--bg:#f4f6fa;--card:#fff;--line:#e3e7ee;--text:#1f2937;--muted:#6b7280;
--accent:#2563eb;--pos:#137333;--posbg:#e6f4ea;--neg:#c5221f;--negbg:#fce8e6;
--warn:#8a5a00;--warnbg:#fff4d1}
*{box-sizing:border-box}
body{margin:0;font:14px/1.5 -apple-system,"Segoe UI",system-ui,sans-serif;
background:var(--bg);color:var(--text);display:flex;min-height:100vh}
nav{width:250px;flex:none;background:#111827;color:#cbd5e1;padding:18px 0;
position:sticky;top:0;height:100vh;overflow:auto}
nav h1{font-size:16px;color:#fff;margin:0 20px 4px}
nav .sub{font-size:12px;color:#94a3b8;margin:0 20px 16px}
nav a{display:block;padding:9px 20px;color:#cbd5e1;text-decoration:none;
border-inline-start:3px solid transparent}
nav a:hover{background:#1f2937;color:#fff}
nav a.on{background:#1f2937;color:#fff;border-inline-start-color:#3b82f6;font-weight:600}
nav a small{display:block;font-weight:400;color:#94a3b8;font-size:11px}
main{flex:1;min-width:0;padding:24px 28px}
h2{margin:0 0 4px;font-size:22px}
.desc{color:var(--muted);margin:0 0 16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:16px 18px;margin-bottom:16px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}
.cards a.card{text-decoration:none;color:inherit;margin:0;transition:.15s}
.cards a.card:hover{border-color:var(--accent);box-shadow:0 2px 8px #0001}
.cards b{display:block;color:var(--accent);margin-bottom:4px;font-size:15px}
.stats{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:16px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:10px 16px;min-width:130px}
.stat b{display:block;font-size:20px}.stat span{color:var(--muted);font-size:12px}
details summary{cursor:pointer;font-weight:600}
form .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));
gap:12px 16px;margin-top:12px}
label{display:block;font-size:12px;font-weight:600;color:#374151}
label small{display:block;font-weight:400;color:var(--muted);line-height:1.3}
input[type=text],input[type=number],input[type=date]{width:100%;padding:6px 8px;
border:1px solid #cbd5e1;border-radius:6px;font:inherit;margin-top:3px}
.row3{display:flex;gap:6px}.row3 input{min-width:0}
.dt{position:relative;display:flex;gap:4px;margin-top:3px}
.dt input[type=text]{margin-top:0;flex:1;min-width:0}
.dt .dtb{flex:none;padding:0 9px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;
color:var(--accent);cursor:pointer;display:flex;align-items:center}
.dt .dtb:hover{background:#f1f5f9}
.dt input.dtp{position:absolute;inset-inline-end:0;bottom:0;width:1px;height:1px;padding:0;
border:0;margin:0;opacity:0;pointer-events:none}
.ms{position:relative}
.ms .fl{display:block;font-size:12px;font-weight:600;color:#374151}
.ms .msb{width:100%;text-align:start;padding:6px 8px;border:1px solid #cbd5e1;border-radius:6px;
background:#fff;font:inherit;margin-top:3px;cursor:pointer;display:flex;justify-content:space-between;gap:8px}
.ms .msb::after{content:"\\25BE";color:var(--muted)}
.ms .msp{display:none;position:absolute;z-index:5;inset-inline-start:0;min-width:100%;max-height:280px;
overflow:auto;background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:6px 10px;
box-shadow:0 4px 14px #0002;margin-top:2px}
.ms.open .msp{display:block}
.ms .msp label{display:block;font-weight:400;font-size:13px;padding:3px 0;white-space:nowrap;cursor:pointer}
.ms .msp .msall{font-weight:600;border-bottom:1px solid var(--line);margin-bottom:3px;padding-bottom:5px}
.checks label{display:inline-block;font-weight:400;margin-right:12px}
.btn{display:inline-block;background:var(--accent);color:#fff;border:0;
padding:8px 18px;border-radius:6px;font:inherit;font-weight:600;cursor:pointer;
text-decoration:none}
.btn.alt{background:#fff;color:var(--accent);border:1px solid var(--accent)}
.actions{margin-top:14px;display:flex;gap:10px;align-items:center}
.note{border-inline-start:4px solid #f59e0b;background:var(--warnbg);color:var(--warn);
padding:10px 14px;border-radius:6px;margin-bottom:14px;white-space:pre-wrap}
.err{border-inline-start-color:var(--neg);background:var(--negbg);color:var(--neg)}
.wrap{overflow:auto;border:1px solid var(--line);border-radius:10px;background:#fff}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th{position:sticky;top:0;background:#f1f5f9;text-align:right;padding:8px 10px;
border-bottom:2px solid var(--line);white-space:nowrap;cursor:pointer;
user-select:none;font-size:12px;text-transform:uppercase;letter-spacing:.03em}
th.l,td.l{text-align:start}
th:hover{background:#e2e8f0}
th.asc::after{content:" \\25B2";font-size:9px}th.desc::after{content:" \\25BC";font-size:9px}
td{padding:6px 10px;border-bottom:1px solid #eef1f5;text-align:right;white-space:nowrap}
tr:hover td{background:#f8fafc}
td.pos{color:var(--pos);background:var(--posbg);font-weight:600}
td.neg{color:var(--neg);background:var(--negbg);font-weight:600}
td.warn{color:var(--warn);background:var(--warnbg);font-weight:600}
td.muted{color:#9ca3af}
td.name{max-width:300px;overflow:hidden;text-overflow:ellipsis}
td a{color:var(--accent);text-decoration:none;font-weight:600}
.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:11px;
font-weight:600;background:#e5e7eb;color:#374151}
.badge.stock{background:#dbeafe;color:#1e40af}.badge.etf{background:#ede9fe;color:#5b21b6}
.badge.warrant,.badge.right{background:#fef3c7;color:#92400e}
.badge.unit{background:#d1fae5;color:#065f46}
.csvbar{display:flex;justify-content:flex-end;direction:ltr;margin:0 0 4px}
.csvbtn{display:flex;align-items:center;padding:4px 6px;border:1px solid #cbd5e1;border-radius:6px;
background:#fff;color:var(--accent);cursor:pointer}
.csvbtn:hover{background:#f1f5f9}
.legend{color:var(--muted);font-size:12px;margin:8px 0 0}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-inline:10px 4px}
@media(max-width:800px){body{display:block}nav{position:static;width:auto;height:auto}}
td{unicode-bidi:plaintext}
html[dir=rtl] th,html[dir=rtl] td{text-align:left}
html[dir=rtl] th.l,html[dir=rtl] td.l{text-align:right}
nav .lang{display:flex;gap:6px;margin:0 20px 14px}
nav .lang a{display:inline-block;padding:3px 14px;border:1px solid #475569;border-radius:5px;font-size:12px}
nav .lang a.on{background:#3b82f6;color:#fff;border-color:#3b82f6}
  nav .lang a.on{background:#3b82f6;color:#fff;border-color:#3b82f6}
  /* Responsive chart workspace */
  :root{--bg:#f1f5f9;--line:#dce4ee;--text:#17243b}
  body{font-size:14px}
  nav{width:238px;box-shadow:2px 0 16px #0f172a10}
  nav .sub{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  main{padding:clamp(14px,2vw,32px);max-width:100%}
  .card{border-radius:14px;box-shadow:0 3px 18px #17243b08}
  .chart-workspace{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(290px,1fr);gap:16px;align-items:start}
  .chart-controls{grid-column:1/-1;margin:0}
  .chart-controls form{display:grid;grid-template-columns:minmax(130px,1fr) minmax(150px,1fr) auto;gap:12px;align-items:end}
  .chart-controls label{min-width:0}
  .chart-controls input{min-height:42px}
  .chart-controls .btn{min-height:42px}
  .chart-online,.chart-analysis{min-width:0;margin:0}
  .chart-online{padding:12px;background:#0b122b;border-color:#1e2b48}
  .chart-analysis textarea{display:block;width:100%;min-height:360px;height:360px;margin-top:8px;resize:vertical;border:1px solid var(--line);border-radius:10px;padding:14px;background:#f8fafc;color:#17243b;font:13px/1.7 ui-monospace,Consolas,monospace;white-space:pre-wrap}
  .chart-analysis textarea:focus{outline:2px solid #93c5fd}
  .chart-section{margin-top:18px}
  .chart-plot{overflow-x:auto;border-radius:14px;border:1px solid var(--line);background:#fff;box-shadow:0 3px 18px #17243b08}
  .chart-plot svg{display:block;width:100%;height:auto;min-width:680px;border:0!important;border-radius:0!important}
  .chart-section-title{font-size:17px;font-weight:700;margin:0 0 10px}
  .chart-workspace .online{width:100%;max-width:none;border-radius:10px}
  .chart-workspace .online .otabs{gap:6px}
  .chart-workspace .online .otabs button{min-height:34px;padding:6px 9px}
  .chart-workspace .online .otabs button:focus-visible{outline:2px solid #93c5fd;outline-offset:2px}
  .chart-workspace .online svg{max-height:360px}
  .chart-legend{margin-top:12px!important}
  .chart-data-table{margin-top:12px!important;max-width:100%}
  .chart-data-table th,.chart-data-table td{font-variant-numeric:tabular-nums}
  html[dir=rtl] .chart-analysis textarea{direction:rtl;text-align:right}
  html[dir=rtl] .chart-controls input[name=ticker],html[dir=rtl] .chart-controls input[name=days]{direction:ltr;text-align:left}
  @media(max-width:1100px){.chart-workspace{grid-template-columns:1fr 1fr}.chart-controls{grid-column:1/-1}}
  @media(max-width:800px){
    body{display:block}nav{position:static;width:auto;height:auto;max-height:none;padding:12px 0;box-shadow:none}
    nav h1{margin:0 16px 4px}nav .sub{margin:0 16px 8px}
    nav .lang{margin:8px 16px}nav>a{display:inline-flex;vertical-align:top;padding:8px 12px;max-width:190px}
    nav a small{display:none}nav a.on{border-inline-start-color:transparent;border-bottom:2px solid #60a5fa}
    main{padding:14px}
    .chart-workspace{grid-template-columns:minmax(0,1fr)}
    .chart-controls{grid-column:auto}
    .chart-controls form{grid-template-columns:1fr 1fr}
    .chart-controls .btn{grid-column:1/-1}
    .chart-analysis textarea{height:300px;min-height:260px}
    .chart-plot svg{min-width:650px}
  }
  @media(max-width:420px){.chart-controls form{grid-template-columns:1fr}.chart-controls .btn{grid-column:auto;width:100%}h2{font-size:20px}.card{padding:12px}.chart-workspace{gap:12px}}
  """
JS = """
document.querySelectorAll('.dt').forEach(function(dt){
  var txt = dt.querySelector('input[type=text]'), pick = dt.querySelector('.dtp');
  function pad(n){return (n < 10 ? '0' : '') + n}
  dt.querySelector('.dtb').addEventListener('click', function(e){
    e.preventDefault();
    var m = /^(\\d{1,2})\\/(\\d{1,2})\\/(\\d{4})$/.exec(txt.value.trim());
    pick.value = m ? m[3] + '-' + pad(+m[2]) + '-' + pad(+m[1]) : '';
    if (pick.showPicker) { try { pick.showPicker(); } catch (err) { pick.focus(); } }
    else pick.focus();
  });
  pick.addEventListener('change', function(){
    var p = pick.value.split('-');
    if (p.length === 3) txt.value = p[2] + '/' + p[1] + '/' + p[0];
  });
});
document.querySelectorAll('.ms').forEach(function(ms){
  var btn = ms.querySelector('.msb'), all = ms.querySelector('.msall input');
  var boxes = Array.from(ms.querySelectorAll('.msp input[type=checkbox]')).filter(function(b){return b !== all});
  function sync(){
    var on = boxes.filter(function(b){return b.checked}), n = on.length;
    all.checked = n === boxes.length;
    all.indeterminate = n > 0 && n < boxes.length;
    btn.textContent = n === boxes.length ? ms.dataset.all : n === 0 ? ms.dataset.none :
      n <= 2 ? on.map(function(b){return b.value}).join(', ') : n + ' ' + ms.dataset.sel;
  }
  btn.addEventListener('click', function(e){
    e.stopPropagation();
    document.querySelectorAll('.ms.open').forEach(function(o){ if (o !== ms) o.classList.remove('open') });
    ms.classList.toggle('open');
  });
  ms.querySelector('.msp').addEventListener('click', function(e){e.stopPropagation()});
  all.addEventListener('change', function(){
    boxes.forEach(function(b){b.checked = all.checked}); sync();
  });
  boxes.forEach(function(b){b.addEventListener('change', sync)});
  ms.closest('form').addEventListener('submit', function(){
    // all (or none) selected = no filter: send nothing so symbols without an exchange stay in
    var n = boxes.filter(function(b){return b.checked}).length;
    if (n === boxes.length || n === 0) {
      boxes.forEach(function(b){b.disabled = true});
      setTimeout(function(){boxes.forEach(function(b){b.disabled = false})}, 0);
    }
  });
  sync();
});
document.addEventListener('click', function(){
  document.querySelectorAll('.ms.open').forEach(function(o){o.classList.remove('open')});
});
document.querySelectorAll('table').forEach(function(table){
  var box = table.closest('.wrap') || table;
  var bar = document.createElement('div');
  bar.className = 'csvbar';
  var btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'csvbtn';
  btn.title = CSV_TITLE;
  btn.setAttribute('aria-label', CSV_TITLE);
  btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
    'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v8M4.5 6.5 8 10l3.5-3.5M2.5 13.5h11"/></svg>';
  btn.addEventListener('click', function(){
    var lines = Array.from(table.rows).map(function(row){
      var out = [];
      Array.from(row.cells).forEach(function(cell){
        out.push('"' + cell.textContent.trim().replace(/"/g, '""') + '"');
        for (var i = 1; i < cell.colSpan; i++) out.push('""');
      });
      return out.join(',');
    });
    var h = document.querySelector('h2');
    var name = ((h ? h.textContent : '') || document.title || 'table').trim().replace(/\\s+/g, '_');
    var url = URL.createObjectURL(new Blob(['\\ufeff' + lines.join('\\r\\n') + '\\r\\n'], {type: 'text/csv;charset=utf-8'}));
    var a = document.createElement('a');
    a.href = url;
    a.download = name + '.csv';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  });
  bar.appendChild(btn);
  box.parentNode.insertBefore(bar, box);
});
document.querySelectorAll('table.sortable th').forEach(function(th, idx){
  th.addEventListener('click', function(){
    var table = th.closest('table'), body = table.tBodies[0];
    var dir = th.classList.contains('asc') ? -1 : 1;
    table.querySelectorAll('th').forEach(function(h){h.classList.remove('asc','desc')});
    th.classList.add(dir === 1 ? 'asc' : 'desc');
    var rows = Array.from(body.rows);
    rows.sort(function(a, b){
      var x = a.cells[idx].dataset.v, y = b.cells[idx].dataset.v;
      var nx = parseFloat(x), ny = parseFloat(y);
      if (x === '' || x === undefined) return 1;
      if (y === '' || y === undefined) return -1;
      if (!isNaN(nx) && !isNaN(ny)) return (nx - ny) * dir;
      return x.localeCompare(y) * dir;
    });
    rows.forEach(function(r){body.appendChild(r)});
  });
});
"""


# --------------------------------------------------------------------------
# Formatting and colouring
# --------------------------------------------------------------------------
def is_missing(v):
    return v is None or (isinstance(v, float) and math.isnan(v)) or \
        (v.__class__.__name__ in ("NaTType", "NAType"))


def human_money(v):
    for limit, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= limit:
            return f"${v / limit:,.2f}{suffix}"
    return f"${v:,.0f}"


ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DEFAULT_LANG = app_config.get("web.default_language", "en")
if DEFAULT_LANG not in i18n.LANGS:
    DEFAULT_LANG = "en"


def dmy(v):
    """Display format dd/mm/yyyy (Israel). Dates inside text are converted too.
    Sorting keys, CSV files and the date pickers keep the ISO form."""
    if isinstance(v, (date, datetime)) or v.__class__.__name__ == "Timestamp":
        return f"{v:%d/%m/%Y}"
    return ISO_DATE.sub(r"\3/\2/\1", str(v))


def fmt(col, v):
    if is_missing(v):
        return "–"
    if isinstance(v, (date, datetime)) or v.__class__.__name__ == "Timestamp":
        return dmy(v)
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, numbers.Integral):
        return f"{int(v):,}"
    if isinstance(v, numbers.Real):
        v = float(v)
        if col in MONEY:
            return human_money(v)
        if col in PCT_SIGNED:
            return f"{v:+.2f}%"
        if col in PCT_PLAIN:
            return f"{v:.2f}%"
        if col == "vol_ratio":
            return f"{v:.2f}x"
        if col in PRICE or col.startswith("first_") or col.startswith("last_"):
            return f"{v:,.4f}" if abs(v) < 1 else f"{v:,.2f}"
        return f"{v:,.4f}".rstrip("0").rstrip(".") if abs(v) < 1 else f"{v:,.2f}"
    return str(v)


def classify(col, v, row, args):
    """CSS class for a cell: pos (green) / warn (yellow) / neg (red) / muted."""
    if is_missing(v):
        return "muted"
    g = lambda name, default: getattr(args, name, default)   # noqa: E731
    if col.startswith("ok_"):
        return {"Y": "pos", "N": "neg"}.get(v, "muted")
    if col in ("growth_pct", "fall_pct", "rise_pct", "net_pct", "ret1", "ret2", "ret3", "ret_5d", "ret_21d", "day_chg",
               "rs1", "rs2", "rs3", "trend_pct", "vol_chg_pct"):
        return "pos" if v > 0 else "neg" if v < 0 else ""
    if col in ("strs", "confirm"):
        return "pos" if v >= 70 else "warn" if v >= 50 else "neg"
    if col == "strs_class":
        return {"strong": "pos", "interesting": "pos", "watch": "warn"}.get(v, "neg")
    if col == "low_recent":
        prev = row.get("low_prev")
        return "" if is_missing(prev) else "pos" if v > prev else "neg"
    if col in ("sma_break", "sma_fast"):
        base = row.get("close") if col == "sma_break" else row.get("sma_slow")
        return "" if is_missing(base) else "pos" if (base > v if col == "sma_break" else v > base) else "neg"
    if col == "from_high_pct":
        drop = g("min_drop", 10.0)
        return "pos" if v >= -drop else "warn" if v >= -2 * drop else "neg"
    if col == "range_pos_pct":
        return "pos" if v >= 66 else "warn" if v >= 33 else "neg"
    if col == "signal":
        return {"near_high": "pos", "recovering": "pos", "bottoming": "warn",
                "diving": "neg"}.get(v, "")
    if col == "atr_pct":
        limit = g("max_atr", 5.0)
        return "pos" if v <= limit * 0.6 else "warn" if v <= limit else "neg"
    if col == "up_pct":
        need = g("min_up_pct", 55.0)
        return "pos" if v >= need else "warn" if v >= need - 10 else "neg"
    if col == "vol_ratio":
        return "pos" if v >= 1.5 else "warn" if v >= 1 else "neg"
    if col == "dist_high":
        near = g("near_high", 5.0)
        return "pos" if v >= -near else "warn" if v >= -2 * near else "neg"
    if col == "max_dd":
        limit = g("max_drawdown", 20.0)
        return "pos" if v >= -limit / 2 else "warn" if v >= -limit else "neg"
    if col == "liquidity":
        need = g("min_liquidity", 1_000_000)
        return "pos" if v >= need else "warn" if v >= need / 10 else "neg"
    if col == "passed":
        total = row.get("computable") or 0
        ratio = v / total if total else 0
        return "pos" if ratio >= 0.8 else "warn" if ratio >= 0.5 else "neg"
    if col in ("sma1", "sma2", "sma3"):
        close = row.get("close")
        return "" if is_missing(close) else "pos" if close > v else "neg"
    if col in ("missing", "gaps"):
        return "" if v == 0 else "warn" if v < 100 else "neg"
    if col in ("days", "history"):
        full = g("range_days", None)
        return "warn" if full and v < full else ""
    if col == "status":
        return "pos" if v == "active" else "muted"
    if col == "source":
        return "warn" if v == "manual" else ""
    return ""


def column_label(col, args):
    """Readable header; screen windows are user-configurable."""
    sma, mom = getattr(args, "sma", None), getattr(args, "momentum", None)
    bench = str(getattr(args, "benchmark", "QQQ")).upper()
    he = i18n.lang() == "he"
    if sma and col in ("sma1", "sma2", "sma3"):
        return f"SMA{sma[int(col[-1]) - 1]}"
    if mom and col in ("ret1", "ret2", "ret3"):
        n = mom[int(col[-1]) - 1]
        return f"תשואה {n} ימים" if he else f"Ret {n}d"
    if mom and col in ("rs1", "rs2", "rs3"):
        n = mom[int(col[-1]) - 1]
        return f"מול {bench} {n} ימים" if he else f"vs {bench} {n}d"
    if he and i18n.col_label(col):
        return i18n.col_label(col)
    if col.startswith("ok_"):
        return col[3:].replace("_", " ")
    return {"ret_5d": "Ret 5d", "day_chg": "Day chg", "vol_ratio": "Vol / avg",
            "dist_high": "From high", "atr_pct": "ATR %", "max_dd": "Max DD",
            "up_pct": "Up days"}.get(col, col.replace("_", " "))


def render_cell(col, v, row, args):
    css = classify(col, v, row, args)
    vt = None if is_missing(v) else i18n.value_text(col, v)
    shown = html.escape(vt or fmt(col, v))
    sort_key = "" if is_missing(v) else (
        str(v)[:10] if not isinstance(v, numbers.Real) or isinstance(v, bool) else repr(float(v)))
    left = col in ("ticker", "name", "exchange", "type", "source", "status",
                   "first_day", "last_day", "trade_date", "prev_trade_date", "signal",
                   "high_day", "low_day", "strs_class")
    if col == "ticker" and not is_missing(v):
        shown = (f'<a href="/chart?ticker={quote(str(v))}" target="_blank" '
                 f'rel="noopener" title="{html.escape(tr("Open the chart in a new tab"))}">'
                 f'{html.escape(str(v))}</a>')
    elif col in ("type", "security_type") and not is_missing(v):
        shown = (f'<span class="badge {html.escape(str(v))}">'
                 f'{html.escape(vt or str(v))}</span>')
    classes = " ".join(c for c in (css, "l" if left else "", "name" if col == "name" else "") if c)
    return f'<td class="{classes}" data-v="{html.escape(sort_key)}">{shown}</td>'


def render_table(df, args, show_all):
    cols = list(df.columns) if show_all else \
        [c for c in df.attrs.get("console", df.columns) if c in df.columns]
    left = {"ticker", "name", "exchange", "type", "source", "status", "first_day",
            "last_day", "trade_date", "prev_trade_date", "signal", "high_day", "low_day",
            "strs_class"}
    head = "".join(
        f'<th class="{"l" if c in left else ""}">{html.escape(column_label(c, args))}</th>'
        for c in cols)
    body = []
    for row in df.to_dict("records"):
        body.append("<tr>" + "".join(render_cell(c, row[c], row, args) for c in cols) + "</tr>")
    return (f'<div class="wrap"><table class="sortable"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>'
            f'<p class="legend">{html.escape(tr("Click a column header to sort."))}'
            f'<i style="background:#e6f4ea"></i>{html.escape(tr("good"))}'
            f'<i style="background:#fff4d1"></i>{html.escape(tr("borderline"))}'
            f'<i style="background:#fce8e6"></i>{html.escape(tr("bad"))}</p>')


# --------------------------------------------------------------------------
# Forms built from the argparse definition
# --------------------------------------------------------------------------
def subparser_of(build_parser, name):
    ap = build_parser()
    for action in ap._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices[name]
    raise KeyError(name)


def option_actions(sub):
    return [a for a in sub._actions
            if a.dest not in ("help", "db", "csv") and a.option_strings]


DATE_FIELDS = ("date_from", "date_to")
DMY_INPUT = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def parse_dmy(flag, text):
    """dd/mm/yyyy (or ISO yyyy-mm-dd) from the web form -> ISO string."""
    m = DMY_INPUT.match(text)
    try:
        return (date(int(m[3]), int(m[2]), int(m[1])) if m
                else date.fromisoformat(text)).isoformat()
    except ValueError:
        raise ValueError(f"{flag}: enter a date as dd/mm/yyyy.") from None


def build_argv(name, sub, query, db):
    argv = [name, "--db", db]
    for a in option_actions(sub):
        flag, vals = a.option_strings[0], [v.strip() for v in query.get(a.dest, [])]
        if a.dest in DATE_FIELDS:
            vals = [parse_dmy(flag, v) if v else v for v in vals]
        if isinstance(a, argparse._StoreTrueAction):
            if vals:
                argv.append(flag)
        elif a.nargs == 3:
            vals = [v for v in vals if v]
            if vals and len(vals) != 3:
                raise ValueError(f"{flag}: enter all three values or leave them blank.")
            if vals:
                argv += [flag, *vals]
        elif a.nargs == "+":
            if a.choices:
                vals = [v for v in vals if v]
            else:
                vals = [p.strip() for v in vals for p in v.split(",") if p.strip()]
            if vals:
                argv += [flag, *vals]
        elif vals and vals[0]:
            argv += [flag, vals[0]]
    return argv


CAL_ICON = ('<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" '
            'stroke-width="1.4"><rect x="2" y="3" width="12" height="11" rx="1.5"/>'
            '<path d="M2 6.5h12M5 1.5v3M11 1.5v3"/></svg>')


def exchange_options(db):
    """Exchange names that have securities in the database ([] when unavailable)."""
    try:
        con = duckdb.connect(db, read_only=True)
        try:
            return [r[0] for r in con.execute(
                "SELECT DISTINCT e.name FROM securities s "
                "JOIN exchanges e USING (exchange_code) ORDER BY 1").fetchall()]
        finally:
            con.close()
    except Exception:           # database missing, locked or old schema
        return []


def render_multiselect(a, label, hint, cur, options):
    """Dropdown with a checkbox per option and a 'select all' entry (like a sheet filter).
    No value in the query means no filter, which is shown as everything ticked."""
    chosen = set(cur) if cur else set(options)
    boxes = "".join(
        f'<label><input type="checkbox" name="{a.dest}" value="{html.escape(o)}"'
        f'{" checked" if o in chosen else ""}> {html.escape(o)}</label>' for o in options)
    return (f'<div class="ms" data-all="{html.escape(tr("All"))}" '
            f'data-none="{html.escape(tr("None"))}" data-sel="{html.escape(tr("selected"))}">'
            f'<span class="fl">{label}</span>'
            f'<button type="button" class="msb"></button>'
            f'<div class="msp"><label class="msall"><input type="checkbox"> '
            f'{html.escape(tr("(Select all)"))}</label>{boxes}</div>'
            f'<small style="display:block;color:var(--muted);line-height:1.3">{hint}</small></div>')


def option_help(a):
    """Option help in the current language. The translation is looked up by the original
    English text; the default number shown comes from config.json."""
    original = getattr(a, "help_orig", a.help)
    text = i18n.help_text(original)
    return app_config.with_default(text, a.default) if hasattr(a, "help_orig") else text


def render_form(name, sub, query, db=None):
    def val(a):
        if a.dest in query:
            return query[a.dest]
        default = a.default
        if isinstance(default, (list, tuple)):
            return [str(x) for x in default]
        return [] if default in (None, False) else [str(default)]

    fields = []
    for a in option_actions(sub):
        label = '<span dir="ltr">' + html.escape(a.option_strings[0]) + '</span>'
        hint = html.escape(option_help(a))
        cur = val(a)
        if isinstance(a, argparse._StoreTrueAction):
            on = " checked" if a.dest in query else ""
            inner = (f'<input type="checkbox" name="{a.dest}" value="1"{on}> '
                     f'{label}<small>{hint}</small>')
            fields.append(f'<div><label>{inner}</label></div>')
        elif a.nargs == 3:
            cur = (cur + ["", "", ""])[:3]
            boxes = "".join(f'<input type="number" step="any" name="{a.dest}" '
                            f'value="{html.escape(c)}">' for c in cur)
            fields.append(f'<div><label>{label}<div class="row3">{boxes}</div>'
                          f'<small>{hint}</small></label></div>')
        elif a.nargs == "+" and a.choices:
            boxes = "".join(
                f'<label><input type="checkbox" name="{a.dest}" value="{html.escape(c)}"'
                f'{" checked" if c in cur else ""}> '
                f'{html.escape(i18n.value_text("type", c) or c)}</label>'
                for c in a.choices)
            fields.append(f'<div class="checks"><label>{label}<small>{hint}</small></label>'
                          f'{boxes}</div>')
        elif a.dest == "exchanges" and db and (options := exchange_options(db)):
            fields.append(f'<div>{render_multiselect(a, label, hint, cur, options)}</div>')
        elif a.nargs == "+":
            text = html.escape(", ".join(cur))
            fields.append(f'<div><label>{label} {html.escape(tr("(comma separated)"))}'
                          f'<input type="text" name="{a.dest}" value="{text}">'
                          f'<small>{hint}</small></label></div>')
        else:
            is_date = a.dest in DATE_FIELDS
            kind = "number" if a.type in (int, float) else "text"
            step = ' step="any"' if a.type is float else ""
            extra = (' dir="ltr" placeholder="dd/mm/yyyy" maxlength="10" '
                     'pattern="\\d{1,2}/\\d{1,2}/\\d{4}"') if is_date else ""
            text = html.escape(dmy(cur[0]) if cur and is_date else cur[0] if cur else "")
            control = f'<input type="{kind}"{step}{extra} name="{a.dest}" value="{text}">'
            if is_date:
                # text box keeps dd/mm/yyyy; the button opens the browser's calendar
                # (an unnamed, hidden date input) and writes the pick back as dd/mm/yyyy
                control = (f'<span class="dt">{control}'
                           f'<button type="button" class="dtb" title="{html.escape(tr("Pick a date"))}" '
                           f'aria-label="{html.escape(tr("Pick a date"))}">{CAL_ICON}</button>'
                           f'<input type="date" class="dtp" tabindex="-1" aria-hidden="true"></span>')
            fields.append(f'<div><label>{label}{control}'
                          f'<small>{hint}</small></label></div>')
    return (f'<form method="get" action="/a/{html.escape(name)}">'
            f'<div class="grid">{"".join(fields)}</div>'
            f'<div class="actions"><button class="btn" type="submit">'
            f'{html.escape(tr("Run"))}</button>'
            f'<a class="btn alt" href="/a/{html.escape(name)}">'
            f'{html.escape(tr("Reset"))}</a></div></form>')


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
def db_summary(db):
    try:
        con = duckdb.connect(db, read_only=True)
        try:
            first, last, days = con.execute(
                "SELECT min(trade_date), max(trade_date), count(*) FROM trading_days").fetchone()
            secs = con.execute("SELECT count(*) FROM securities").fetchone()[0]
            rows = con.execute("SELECT count(*) FROM daily_prices").fetchone()[0]
            splits = con.execute(
                "SELECT count(*) FROM splits WHERE status = 'active'").fetchone()[0]
        finally:
            con.close()
        return {"first": first, "last": last, "days": days, "securities": secs,
                "rows": rows, "splits": splits}
    except Exception:           # database missing, locked or old schema
        return None


def lang_switch():
    path = getattr(i18n.CTX, "path", "/")
    qs = getattr(i18n.CTX, "qs", "")
    links = []
    for code, text in (("en", "EN"), ("he", "HE")):
        href = f"{path}?{qs}{'&' if qs else ''}lang={code}"
        on = ' class="on"' if i18n.lang() == code else ""
        links.append(f'<a href="{html.escape(href)}"{on}>{text}</a>')
    return (f'<div class="lang" title="{html.escape(tr("Language"))}">'
            + "".join(links) + "</div>")


def page(analyses, current, db, body, title):
    on_home = ' class="on"' if current is None else ""
    on_chart = ' class="on"' if current == "chart" else ""
    on_cmp = ' class="on"' if current == "symbol-comparison" else ""
    items = [f'<a href="/"{on_home}>{html.escape(tr("Home"))}</a>',
             f'<a href="/chart"{on_chart}>{html.escape(tr("chart"))}'
             f'<small>{html.escape(tr("Price and volume chart of a symbol"))}</small></a>',
             f'<a href="/symbol-comparison"{on_cmp}>{html.escape(tr("Symbol comparison"))}'
             f'<small>{html.escape(tr("Compare selected symbols in one chart"))}</small></a>']
    for name, (description, _, _) in analyses.items():
        on = ' class="on"' if name == current else ""
        menu, desc = i18n.analysis_title(name, description)
        sub = name if menu != name else desc.split(",")[0].split(" (")[0][:48]
        items.append(f'<a href="/a/{html.escape(name)}"{on}>{html.escape(menu)}'
                     f'<small>{html.escape(sub)}</small></a>')
    code = i18n.lang()
    direction = "rtl" if code == "he" else "ltr"
    app = html.escape(tr("Nasdaq analysis"))
    return (f'<!doctype html><html lang="{code}" dir="{direction}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)} - {app}</title><style>{CSS}</style></head>'
            f'<body><nav><h1>{app}</h1><p class="sub" dir="ltr">{html.escape(db)}</p>'
            f'{lang_switch()}{"".join(items)}</nav><main>{body}</main>'
            f'<script>var CSV_TITLE={json.dumps(tr("Export table to CSV"))};{JS}</script>'
            f'</body></html>')


def stats_html(s):
    if not s:
        return ""
    cells = [(tr("Trading days"), f"{s['days']:,}"), (tr("From"), dmy(s["first"])),
             (tr("To"), dmy(s["last"])), (tr("Securities"), f"{s['securities']:,}"),
             (tr("Price rows"), f"{s['rows']:,}"), (tr("Active splits"), f"{s['splits']:,}")]
    return '<div class="stats">' + "".join(
        f'<div class="stat"><b>{html.escape(v)}</b><span>{html.escape(k)}</span></div>'
        for k, v in cells) + "</div>"


def analysis_heading(name, description):
    menu, desc = i18n.analysis_title(name, description)
    extra = ""
    if menu != name:
        extra = (f' <small style="color:var(--muted);font-weight:400">'
                 f'(<bdi>{html.escape(name)}</bdi>)</small>')
    return f'<h2>{html.escape(menu)}{extra}</h2><p class="desc">{html.escape(desc)}</p>'


def home_page(analyses, db):
    s = db_summary(db)
    cards = ""
    for n, (d, _, _) in analyses.items():
        menu, desc = i18n.analysis_title(n, d)
        cards += (f'<a class="card" href="/a/{html.escape(n)}"><b>{html.escape(menu)}</b>'
                  f'{html.escape(desc)}</a>')
    note = "" if s else (
        '<div class="note err">'
        + html.escape(tr("Database not available: {db}. Create it with load_csv_to_db.py.",
                         db=db)) + '</div>')
    return (f'<h2>{html.escape(tr("Nasdaq analysis"))}</h2>'
            f'<p class="desc">{html.escape(tr("Pick an analysis."))}</p>'
            f'{note}{stats_html(s)}<div class="cards">{cards}</div>')


def analysis_page(analyses, build_parser, run_analysis, db, name, query, show_all):
    description = analyses[name][0]
    sub = subparser_of(build_parser, name)
    form = render_form(name, sub, query, db)
    head = analysis_heading(name, description) + stats_html(db_summary(db))
    body = (f'<details class="card" open><summary>{html.escape(tr("Options"))}</summary>'
            f'{form}</details>')
    notes, error, result_html = "", "", ""
    result, args, info = run_query(build_parser, run_analysis, db, name, sub, query)
    if isinstance(result, str):
        error = result
    else:
        notes = info["notes"]
        result_html = result_block(name, query, result, args, info, show_all)
    if error:
        body += f'<div class="note err">{html.escape(error)}</div>'
    if notes:
        body += f'<div class="note">{html.escape(notes)}</div>'
    return head + body + result_html


def run_query(build_parser, run_analysis, db, name, sub, query):
    """-> (DataFrame | error string, args, info dict)."""
    try:
        argv = build_argv(name, sub, query, db)
    except ValueError as e:
        return i18n.tr_msg(str(e)), None, None
    err = io.StringIO()
    with RUN_LOCK:
        out = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                args = build_parser().parse_args(argv)
            with contextlib.redirect_stdout(out):
                result, info = run_analysis(args)
        except SystemExit:
            text = err.getvalue().strip().splitlines()
            return (i18n.tr_msg(text[-1]) if text else tr("Invalid options.")), None, None
        except ValueError as e:
            return i18n.tr_msg(str(e)), None, None
        except duckdb.Error as e:
            return tr("Database error: {e}", e=e), None, None
    # the analysis' own printed lines (warnings such as "Not computable ...")
    info["notes"] = dmy(i18n.tr_msg(
        "\n".join(l for l in out.getvalue().splitlines() if l.strip())))
    return result, args, info


def result_block(name, query, result, args, info, show_all):
    summary = (f'<p class="desc">'
               f'{html.escape(tr("{a} to {b}", a=dmy(info["date_from"]), b=dmy(info["date_to"])))}'
               f' &middot; {html.escape(tr("{n} trading days", n=info["days"]))}'
               f' &middot; <b>{html.escape(tr("{n} rows", n=format(len(result), ",")))}</b></p>')
    pairs = [(k, v) for k, vs in query.items() for v in vs if k != "all"]
    qs = "&".join(f"{quote(k)}={quote(v)}" for k, v in pairs)
    csv_link = f'/a/{quote(name)}.csv' + (f"?{qs}" if qs else "")
    has_subset = "console" in result.attrs
    toggle = ""
    if has_subset:
        other = "" if show_all else "&all=1"
        label = tr("Show fewer columns") if show_all else tr("Show all metrics")
        toggle = (f'<a class="btn alt" href="/a/{quote(name)}?{qs}{other}">{label}</a>')
    actions = (f'<div class="actions" style="margin:0 0 10px">'
               f'<a class="btn alt" href="{html.escape(csv_link)}">'
               f'{html.escape(tr("Download CSV"))}</a>{toggle}</div>')
    if result.empty:
        return (summary + actions + '<div class="note">'
                + html.escape(tr("No results for these options.")) + '</div>')
    return summary + actions + render_table(result, args, show_all)


# --------------------------------------------------------------------------
# Symbol chart (opens in a new tab from any ticker link)
# --------------------------------------------------------------------------
CHART_DEFAULT_DAYS = int(app_config.get("web.chart_default_days", 10))
CHART_MAX_DAYS = int(app_config.get("web.chart_max_days", 2000))
CHART_NOTE = ("Prices and volume are split-adjusted with the active rows of the <b>splits</b> "
              "table; <b>Raw</b> columns are as traded. Change is versus the previous day shown. "
              "Hover a candle for its values and its % change since the first close in the chart.")
UP, DOWN, FLAT, LINE = "#137333", "#c5221f", "#6b7280", "#2563eb"


def chart_data(db, ticker, days):
    """(info dict | None, rows) for the last `days` trading days in the database.
    Prices are split-adjusted; days without data for the symbol are kept as
    empty rows so gaps are visible."""
    con = duckdb.connect(db, read_only=True)
    try:
        slots = [r[0] for r in con.execute(
            "SELECT trade_date FROM trading_days ORDER BY trade_date DESC LIMIT ?",
            [days]).fetchall()][::-1]
        if not slots:
            return None, []
        recs = {r[0]: r for r in con.execute("""
            SELECT trade_date, open, high, low, close, volume, raw_close, raw_volume,
                   split_factor, name, exchange, security_type
            FROM v_adjusted_prices WHERE ticker = ? AND trade_date BETWEEN ? AND ?
        """, [ticker, slots[0], slots[-1]]).fetchall()}
        total = con.execute(
            "SELECT count(*) FROM v_adjusted_prices WHERE ticker = ?", [ticker]).fetchone()[0]
    finally:
        con.close()
    any_rec = next(iter(recs.values()), None)
    info = {"ticker": ticker, "total_days": total, "first": slots[0], "last": slots[-1],
            "name": any_rec[9] if any_rec else None,
            "exchange": any_rec[10] if any_rec else None,
            "type": any_rec[11] if any_rec else None}
    rows = []
    for d in slots:
        r = recs.get(d)
        rows.append({"date": d, "has": r is not None,
                     **(dict(zip(("open", "high", "low", "close", "volume", "raw_close",
                                  "raw_volume", "factor"), r[1:9])) if r else {})})
    return info, rows


def _nice_ticks(lo, hi, count=5):
    span = hi - lo
    raw = span / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    ticks, v = [], start
    while v <= hi + step * 0.001:
        if v >= lo - step * 0.001:
            ticks.append(v)
        v += step
    return ticks, step


def _price_text(v, step=None):
    if step is not None and step < 0.01:
        return f"{v:,.4f}"
    return f"{v:,.2f}" if abs(v) >= 1 or step is None or step >= 0.01 else f"{v:,.4f}"


def chart_svg(rows):
    W, H = 980, 520
    L, R, T = 76, 20, 16
    price_h, vol_top, vol_h = 310, 356, 104
    inner = W - L - R
    n = len(rows)
    slot = inner / n
    body_w = max(2.0, min(slot * 0.6, 44))
    have = [r for r in rows if r["has"]]
    lo = min(r["low"] for r in have)
    hi = max(r["high"] for r in have)
    pad = (hi - lo) * 0.06 or max(abs(hi) * 0.02, 0.01)
    lo, hi = lo - pad, hi + pad
    ticks, step = _nice_ticks(lo, hi)
    vmax = max((r["volume"] or 0) for r in have) or 1

    def y(v):
        return T + price_h * (1 - (v - lo) / (hi - lo))

    def x(i):
        return L + slot * (i + 0.5)

    out = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" '
           f'style="direction:ltr;background:#fff;border:1px solid var(--line);border-radius:10px">']
    for t in ticks:                                       # grid + price axis
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}" '
                   f'stroke="#e5e7eb"/><text x="{L - 8}" y="{y(t) + 4:.1f}" font-size="11" '
                   f'text-anchor="end" fill="#6b7280">{_price_text(t, step)}</text>')
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{vol_top + vol_h}" y2="{vol_top + vol_h}" '
               f'stroke="#9ca3af"/>')
    out.append(f'<text x="{L - 8}" y="{vol_top + 10}" font-size="11" text-anchor="end" '
               f'fill="#6b7280">{_short_num(vmax)}</text>'
               f'<text x="{L - 8}" y="{vol_top + vol_h}" font-size="11" text-anchor="end" '
               f'fill="#6b7280">0</text>')
    every = max(1, math.ceil(n / 9))
    for i, r in enumerate(rows):
        if i % every == 0 or i == n - 1:
            out.append(f'<text x="{x(i):.1f}" y="{vol_top + vol_h + 18}" font-size="11" '
                       f'text-anchor="middle" fill="#6b7280">{dmy(r["date"])}</text>')
        if not r["has"]:                                   # missing day
            out.append(f'<rect x="{x(i) - slot / 2:.1f}" y="{T}" width="{slot:.1f}" '
                       f'height="{vol_top + vol_h - T}" fill="#fff4d1" opacity=".55">'
                       f'<title>{html.escape(tr("{d}: no data for this symbol", d=dmy(r["date"])))}'
                       f'</title></rect>')
            continue
        color = UP if r["close"] > r["open"] else DOWN if r["close"] < r["open"] else FLAT
        since = (tr("start of chart") if r is have[0] else
                 tr("{p} since {d} close",
                    p=f'{(r["close"] / have[0]["close"] - 1) * 100:+.2f}%',
                    d=dmy(have[0]["date"])))
        change = tr("Change: {since}", since=since)
        tip = html.escape(
            f'{dmy(r["date"])}\n{tr("Open")} {r["open"]:,.4f}  {tr("High")} {r["high"]:,.4f}\n'
            f'{tr("Low")} {r["low"]:,.4f}  {tr("Close")} {r["close"]:,.4f}\n'
            f'{tr("Volume")} {r["volume"]:,.0f}\n{change}')
        top, bottom = y(max(r["open"], r["close"])), y(min(r["open"], r["close"]))
        vh = vol_h * (r["volume"] or 0) / vmax
        out.append(
            f'<g><title>{tip}</title>'
            f'<rect x="{x(i) - slot / 2:.1f}" y="{T}" width="{slot:.1f}" '
            f'height="{vol_top + vol_h - T}" fill="transparent"/>'
            f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{y(r["high"]):.1f}" '
            f'y2="{y(r["low"]):.1f}" stroke="{color}" stroke-width="1.5"/>'
            f'<rect x="{x(i) - body_w / 2:.1f}" y="{top:.1f}" width="{body_w:.1f}" '
            f'height="{max(bottom - top, 1.5):.1f}" fill="{color}"/>'
            f'<rect x="{x(i) - body_w / 2:.1f}" y="{vol_top + vol_h - vh:.1f}" '
            f'width="{body_w:.1f}" height="{max(vh, 0.5):.1f}" fill="{color}" opacity=".55"/>'
            f'</g>')
    pts = [(x(i), y(r["close"])) for i, r in enumerate(rows) if r["has"]]
    if len(pts) > 1:
        out.append('<polyline fill="none" stroke="%s" stroke-width="1.6" '
                   'stroke-dasharray="5 3" points="%s"/>'
                   % (LINE, " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)))
    out.append("</svg>")
    return "".join(out)


def _short_num(v):
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= limit:
            return f"{v / limit:.1f}{suffix}"
    return f"{v:,.0f}"


def chart_legend():
    def sw(color, shape="box"):
        if shape == "line":
            return (f'<svg width="26" height="10"><line x1="0" x2="26" y1="5" y2="5" '
                    f'stroke="{color}" stroke-width="2" stroke-dasharray="5 3"/></svg>')
        return (f'<span style="display:inline-block;width:12px;height:12px;'
                f'background:{color};border-radius:2px"></span>')
    items = [(sw(UP), tr("Up day (close above open)")), (sw(DOWN), tr("Down day (close below open)")),
             (sw(FLAT), tr("Unchanged day")),
             (sw(LINE, "line"), tr("Close price line")),
             ('<span style="display:inline-block;width:2px;height:14px;background:#374151">'
              '</span>', tr("Wick: day low to day high")),
             ('<span style="display:inline-block;width:12px;height:12px;background:#6b7280;'
              'opacity:.55;border-radius:2px"></span>', tr("Bottom bars: volume (shares)")),
             ('<span style="display:inline-block;width:12px;height:12px;background:#fff4d1;'
              'border:1px solid #e5d9a6;border-radius:2px"></span>', tr("No data that day"))]
    return ('<div class="card chart-legend" style="display:flex;flex-wrap:wrap;gap:8px 22px;'
            'align-items:center;margin-top:10px;font-size:12px">'
            + "".join(f'<span style="display:inline-flex;gap:6px;align-items:center">{s}'
                      f'{html.escape(t)}</span>' for s, t in items) + '</div>')


def chart_table(rows):
    cols = [("Date", "date"), ("Open", "open"), ("High", "high"), ("Low", "low"),
            ("Close", "close"), ("Change", "chg"), ("Volume", "volume"),
            ("Value traded", "value"), ("Raw close", "raw_close"),
            ("Raw volume", "raw_volume"), ("Split factor", "factor")]
    head = "".join(f'<th class="{"l" if c == "date" else ""}">{html.escape(tr(t))}</th>' for t, c in cols)
    body, prev = [], None
    for r in rows:
        if not r["has"]:
            body.append(f'<tr><td class="l">{dmy(r["date"])}</td>'
                        f'<td class="warn l" colspan="{len(cols) - 1}">'
                        f'{html.escape(tr("no data for this symbol"))}</td></tr>')
            continue
        chg = (r["close"] / prev - 1) * 100 if prev else None
        prev = r["close"]
        cls = "" if chg is None else "pos" if chg > 0 else "neg" if chg < 0 else ""
        up = "pos" if r["close"] > r["open"] else "neg" if r["close"] < r["open"] else ""
        cells = [
            f'<td class="l">{dmy(r["date"])}</td>',
            f'<td>{r["open"]:,.4f}</td>',
            f'<td>{r["high"]:,.4f}</td>', f'<td>{r["low"]:,.4f}</td>',
            f'<td class="{up}">{r["close"]:,.4f}</td>',
            f'<td class="{cls or "muted"}">{"–" if chg is None else f"{chg:+.2f}%"}</td>',
            f'<td>{r["volume"]:,.0f}</td>',
            f'<td>{human_money(r["close"] * r["volume"])}</td>',
            f'<td>{r["raw_close"]:,.4f}</td>', f'<td>{r["raw_volume"]:,.0f}</td>',
            f'<td class="{"warn" if r["factor"] != 1 else ""}">{r["factor"]:g}</td>']
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<div class="wrap chart-data-table" style="margin-top:14px"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>'
            f'<p class="legend">{tr(CHART_NOTE)}</p>')


# Online (live) chart from Yahoo Finance via yfinance, shown next to the form.
ONLINE_RANGES = {"1D": ("1d", "5m"), "5D": ("5d", "15m"), "1M": ("1mo", "1d"),
                 "6M": ("6mo", "1d"), "YTD": ("ytd", "1d"), "1Y": ("1y", "1d"),
                 "5Y": ("5y", "1wk"), "MAX": ("max", "1mo")}

ONLINE_CSS = """
.online{background:#0a0a23;color:#cbd5e1;border-radius:8px;padding:10px;width:620px;max-width:100%}
.online .otabs{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:6px}
.online .otabs button{background:none;border:1px solid transparent;color:#cbd5e1;
padding:3px 8px;border-radius:4px;font:inherit;font-size:12px;font-weight:600;cursor:pointer}
.online .otabs button.on{border-color:#60a5fa;background:#1e293b;color:#fff}
.online .oinfo{font-size:13px;margin:0 0 4px;min-height:20px}
.online svg{width:100%;height:auto;display:block}
.online text{fill:#cbd5e1;font-size:11px}
"""

ONLINE_JS = """
(function(){
var box=document.getElementById('online');if(!box)return;
var tk=box.dataset.ticker,svg=box.querySelector('svg'),info=box.querySelector('.oinfo');
var W=620,H=330,L=8,R=62,PT=10,PB=200,VT=225,VB=290,NS='http://www.w3.org/2000/svg';
function el(n,a,t){var e=document.createElementNS(NS,n);for(var k in a)e.setAttribute(k,a[k]);
if(t!==undefined)e.textContent=t;svg.appendChild(e);return e;}
function tfmt(ms,intra){var d=new Date(ms);return intra?
d.toLocaleTimeString('en-US',{timeZone:'America/New_York',hour:'numeric',minute:'2-digit'}):
d.toLocaleDateString('en-GB',{timeZone:'America/New_York',day:'2-digit',month:'short',year:'2-digit'});}
function draw(d,intra){
svg.innerHTML='';
var n=d.t.length,min=Math.min.apply(null,d.c),max=Math.max.apply(null,d.c),pad=(max-min)*0.08||1;
min-=pad;max+=pad;
var base=d.prev||d.c[0],last=d.c[n-1],up=last>=base,col=up?'#16a34a':'#e11d48';
function X(i){return L+(W-L-R)*(n>1?i/(n-1):0.5);}
function Y(v){return PT+(PB-PT)*(max-v)/(max-min);}
for(var g=0;g<=5;g++){var v=min+(max-min)*g/5,y=Y(v);
el('line',{x1:L,x2:W-R,y1:y,y2:y,stroke:'#1e293b'});
el('text',{x:W-R+6,y:y+4},v.toFixed(2));}
var p='M'+X(0)+','+PB;
for(var i=0;i<n;i++)p+=' L'+X(i)+','+Y(d.c[i]);
p+=' L'+X(n-1)+','+PB+' Z';
el('path',{d:p,fill:col,'fill-opacity':0.55,stroke:col});
if(base>min&&base<max)el('line',{x1:L,x2:W-R,y1:Y(base),y2:Y(base),stroke:'#94a3b8','stroke-dasharray':'4 4'});
var vm=Math.max.apply(null,d.v)||1;
el('text',{x:L,y:VT-6},'Volume');
el('line',{x1:L,x2:W-R,y1:VB,y2:VB,stroke:'#1e293b'});
var vp='';
for(var j=0;j<n;j++)vp+='M'+X(j)+','+VB+' V'+(VB-(VB-VT)*d.v[j]/vm);
el('path',{d:vp,stroke:'#f59e0b','stroke-width':Math.max(1,(W-L-R)/n*0.8),fill:'none'});
el('text',{x:W-R+6,y:VT+4},vm>=1e6?(vm/1e6).toFixed(1)+'M':vm>=1e3?(vm/1e3).toFixed(0)+'k':vm);
el('text',{x:W-R+6,y:VB+4},'0');
for(var k=0;k<5;k++){var ix=Math.round((n-1)*k/4);
el('text',{x:Math.min(X(ix),W-R-26),y:H-16},tfmt(d.t[ix],intra));}
var ch=last-base,pc=ch/base*100;
info.textContent=tk+'  '+last.toFixed(2)+'  '+(ch>=0?'+':'')+ch.toFixed(2)+' ('+(pc>=0?'+':'')+pc.toFixed(2)+'%)';
info.style.color=up?'#4ade80':'#fb7185';}
function load(r){
box.querySelectorAll('.otabs button').forEach(function(b){b.className=b.dataset.r===r?'on':'';});
info.style.color='';info.textContent='...';svg.innerHTML='';
fetch('/online?ticker='+encodeURIComponent(tk)+'&range='+r).then(function(x){return x.json();})
.then(function(d){if(d.error){info.textContent=d.error;return;}draw(d,r==='1D'||r==='5D');})
.catch(function(e){info.textContent=String(e);});}
box.querySelectorAll('.otabs button').forEach(function(b){b.onclick=function(){load(b.dataset.r);};});
load('1D');
})();
"""


def online_data(ticker, rng):
    """Price/volume series of `ticker` for one range tab, from Yahoo Finance."""
    import yfinance as yf
    period, interval = ONLINE_RANGES[rng]
    t = yf.Ticker(ticker)
    hist = t.history(period=period, interval=interval).dropna(subset=["Close"])
    if hist.empty:
        return {"error": f"No online data for {ticker}."}
    prev = None
    if rng == "1D":       # day change is measured against the previous close
        info = t.info
        prev = info.get("previousClose") or info.get("regularMarketPreviousClose")
    return {"t": [int(ts.timestamp() * 1000) for ts in hist.index],
            "c": [float(x) for x in hist["Close"]],
            "v": [int(x) for x in hist["Volume"].fillna(0)],
            "prev": prev}


FMP_CACHE_DIR = Path(__file__).with_name(".cache") / "fmp"
FMP_CACHE_SECONDS = 24 * 60 * 60      # a cached FMP response is reused for 1 day


def fmp_rows(symbol, last):
    """(rows, grades) for the analysis box from Financial Modeling Prep (key in
    config.json "fmp.api_key"): fundamentals / analyst rows, and the latest analyst
    grade actions as text lines. ([], []) without a key or when nothing came back."""
    key = app_config.get("fmp.api_key")
    if not key:
        return [], []
    from concurrent.futures import ThreadPoolExecutor
    from urllib.error import HTTPError
    from urllib.request import urlopen
    timeout = float(app_config.get("fmp.timeout_seconds", 10))
    restricted = []          # endpoints FMP refused with 402 (symbol not in the plan)
    apis = app_config.section("fmp.apis")     # "<endpoint>": "enable" | "disable"

    def fetch(endpoint):
        if str(apis.get(endpoint, "enable")).strip().lower() == "disable":
            return [] if endpoint == "grades" else {}
        cache_file = FMP_CACHE_DIR / (re.sub(r"[^\w.^=-]", "_", f"{endpoint}_{symbol}") + ".json")
        try:
            if time.time() - cache_file.stat().st_mtime < FMP_CACHE_SECONDS:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
            else:
                raise OSError("cache expired")
        except (OSError, ValueError):
            data = None
        try:
            if data is None:
                url = (f"https://financialmodelingprep.com/stable/{endpoint}"
                       f"?{urlencode({'symbol': symbol, 'apikey': key})}")
                with urlopen(url, timeout=timeout) as r:
                    data = json.loads(r.read())
                try:
                    FMP_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    cache_file.write_text(json.dumps(data), encoding="utf-8")
                except OSError:
                    pass
            if endpoint == "grades":
                return data if isinstance(data, list) else []
            return data[0] if isinstance(data, list) and data else {}
        except HTTPError as e:
            if e.code == 402:
                restricted.append(endpoint)
            return [] if endpoint == "grades" else {}
        except Exception:
            return [] if endpoint == "grades" else {}

    names = ("profile", "ratios-ttm", "financial-scores", "grades-consensus",
             "price-target-consensus", "grades")
    with ThreadPoolExecutor(len(names)) as ex:
        prof, rat, sc, gr, pt, grades = ex.map(fetch, names)

    def val(d, k, nd=2, mult=1):
        x = d.get(k)
        return round(x * mult, nd) if isinstance(x, (int, float)) else None

    target = val(pt, "targetConsensus")
    consensus = None
    if gr.get("consensus"):
        consensus = (f"{gr['consensus']} ({gr.get('strongBuy', 0) + gr.get('buy', 0)} "
                     f"{tr('buy')}, {gr.get('hold', 0)} {tr('hold')}, "
                     f"{gr.get('sell', 0) + gr.get('strongSell', 0)} {tr('sell')})")
    rows = [
        ("Sector", prof.get("sector") or None),
        ("Industry", prof.get("industry") or None),
        ("P/E (TTM)", val(rat, "priceToEarningsRatioTTM")),
        ("P/S (TTM)", val(rat, "priceToSalesRatioTTM")),
        ("P/B (TTM)", val(rat, "priceToBookRatioTTM")),
        ("Gross margin %", val(rat, "grossProfitMarginTTM", 1, 100)),
        ("Net margin %", val(rat, "netProfitMarginTTM", 1, 100)),
        ("Debt to equity", val(rat, "debtToEquityRatioTTM")),
        ("Current ratio", val(rat, "currentRatioTTM")),
        ("Dividend yield %", val(rat, "dividendYieldTTM", 2, 100)),
        ("Piotroski score (0-9)", sc.get("piotroskiScore")),
        ("Altman Z-score", val(sc, "altmanZScore")),
        ("Analyst consensus", consensus),
        ("Analyst price target", None if not target else
         f"{target} ({(target / last - 1) * 100:+.1f}%)"),
    ]
    rows = [r for r in rows if r[1] is not None]
    if restricted:
        rows.append(("Note", tr("Ratios and analyst data are not available for this "
                                "symbol on the current FMP plan.")))
    grades = sorted(grades, key=lambda g: g.get("date", ""), reverse=True)
    recent = [g for g in grades if g.get("date", "") >= str(date.today() - timedelta(days=90))]
    lines = []
    if recent:
        up = sum(1 for g in recent if g.get("action") == "upgrade")
        down = sum(1 for g in recent if g.get("action") == "downgrade")
        lines.append(tr("Last 90 days: {n} grade actions, {u} upgrades, {d} downgrades",
                        n=len(recent), u=up, d=down))
    for g in grades[:10]:
        prev, new = g.get("previousGrade") or "-", g.get("newGrade") or "-"
        change = new if prev == new else f"{prev} -> {new}"
        lines.append(f"{g.get('date', '')}  {g.get('gradingCompany', '')}: {change} "
                     f"({g.get('action', '')})")
    return rows, lines


def analysis_text(symbol):
    """Plain-text analysis of one symbol from 1 year of daily Yahoo data, in the
    current interface language."""
    import numpy as np
    import yfinance as yf

    def num(x, nd):          # None for NaN / inf so the text never shows 'nan'
        return round(float(x), nd) if x is not None and np.isfinite(x) else None

    t = yf.Ticker(symbol)
    df = t.history(period="1y", interval="1d", auto_adjust=True)
    if df.empty or len(df) < 20:
        raise ValueError(f"Not enough daily history for {symbol}")
    close, vol = df["Close"], df["Volume"]
    last = float(close.iloc[-1])

    ann_vol = float(close.pct_change().dropna().std() * np.sqrt(252))
    ret_5d = last / close.iloc[-6] - 1 if len(close) >= 6 else None
    ret_21d = last / close.iloc[-22] - 1 if len(close) >= 22 else None
    sma20 = close.rolling(20).mean().iloc[-1]
    sma50 = close.rolling(50).mean().iloc[-1] if len(close) >= 50 else None
    drawdown = close / close.cummax() - 1.0
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs.iloc[-1])
    avg_vol = vol.rolling(20).mean().iloc[-1]
    rel_vol = vol.iloc[-1] / avg_vol if avg_vol > 0 else None
    cap = t.info.get("marketCap")
    from_high = (last / df["High"].max() - 1) * 100
    above_low = (last / df["Low"].min() - 1) * 100
    dd_now, dd_max = drawdown.iloc[-1] * 100, drawdown.min() * 100
    vs20 = (last / sma20 - 1) * 100
    vs50 = None if sma50 is None else (last / sma50 - 1) * 100
    vol_pct = ann_vol * 100

    pct = lambda x: None if x is None else num(x * 100, 2)
    rows = [
        ("As of", str(df.index[-1].date())),
        ("Last close", num(last, 4)),
        ("5-day return %", pct(ret_5d)),
        ("21-day return %", pct(ret_21d)),
        ("Vs 20-day average %", num(vs20, 2)),
        ("Vs 50-day average %", None if vs50 is None else num(vs50, 2)),
        ("RSI (14)", num(rsi, 1)),
        ("From 1-year high %", num(from_high, 2)),
        ("Above 1-year low %", num(above_low, 2)),
        ("Drop from peak %", num(dd_now, 2)),
        ("Max drawdown %", num(dd_max, 2)),
        ("Annualized volatility %", num(vol_pct, 1)),
        ("Volume vs 20-day average (x)", None if rel_vol is None else num(rel_vol, 2)),
        ("Market cap", human_money(cap) if cap else None),
    ]
    flags = []
    if vol_pct > 80:
        flags.append("Extreme volatility (above 80% a year)")
    if np.isfinite(rsi) and rsi >= 70:
        flags.append("Overbought (RSI 70 or more)")
    elif np.isfinite(rsi) and rsi <= 30:
        flags.append("Oversold (RSI 30 or less)")
    if from_high > -10:
        flags.append("Near the 1-year high (within 10%)")
    if rel_vol is not None and rel_vol >= 2.0:
        flags.append("Volume spike (2x the 20-day average or more)")

    # ---- key takeaways (each entry: translation key + its values) ----------
    notes = []
    if from_high >= -10:
        notes.append(("Momentum vs. extension: trading {a:.1f}% below its 1-year high (and "
                      "{b:.1f}% above the low), so trend strength is intact but pullback "
                      "risk is elevated.", dict(a=abs(from_high), b=above_low)))
    elif dd_now <= -30:
        notes.append(("Drawdown regime: currently {a:.1f}% off its peak (max drawdown in the "
                      "window {b:.1f}%), putting it in repair/rebound territory.",
                      dict(a=abs(dd_now), b=abs(dd_max))))
    elif ret_21d is not None:
        notes.append(("Mid-range positioning: {a:.1f}% below the 1-year high and {b:+.1f}% "
                      "over about 1 month.", dict(a=abs(from_high), b=ret_21d * 100)))
    else:
        notes.append(("Mid-range positioning: {a:.1f}% below the 1-year high.",
                      dict(a=abs(from_high))))
    if vs50 is not None:
        where = ("above both the 20-day and 50-day averages" if vs20 > 0 and vs50 > 0 else
                 "below both the 20-day and 50-day averages" if vs20 < 0 and vs50 < 0 else
                 "mixed versus the 20-day and 50-day averages")
        notes.append(("Trend: {t} ({a:+.1f}% vs 20-day average, {b:+.1f}% vs 50-day "
                      "average; RSI14 {r}).",
                      dict(t=tr(where), a=vs20, b=vs50, r=num(rsi, 1) if np.isfinite(rsi) else "-")))
    if vol_pct >= 80:
        notes.append(("Volatility: extreme annualized volatility ({v:.0f}%) - expect sharp gaps "
                      "and favor limit orders and smaller sizing.", dict(v=vol_pct)))
    elif vol_pct >= 45:
        notes.append(("Volatility: elevated annualized volatility ({v:.0f}%) - wide stops or "
                      "position caps matter.", dict(v=vol_pct)))
    else:
        notes.append(("Volatility: moderate annualized volatility ({v:.0f}%).", dict(v=vol_pct)))
    if rel_vol is not None and rel_vol >= 2.0:
        notes.append(("Volume: heavy participation ({v:.2f}x the 20-day average), signaling "
                      "strong conviction or event flow.", dict(v=rel_vol)))
    elif rel_vol is not None and rel_vol < 0.6:
        notes.append(("Volume: light participation ({v:.2f}x the 20-day average), so moves "
                      "can be noisy.", dict(v=rel_vol)))
    if cap:
        notes.append(("Size check: market cap about {m:,.1f}M; still verify dilution and "
                      "filings for small caps.", dict(m=cap / 1e6)))
    else:
        notes.append(("Data caveat: market cap was not returned; verify sizing and float in "
                      "filings.", {}))

    lines = [tr("Analysis of {t} (daily data, 1 year)", t=symbol), ""]
    lines += [f"{tr(k)}: {'-' if v is None else v}" for k, v in rows]
    fmp, grades = fmp_rows(symbol, last)
    if fmp:
        lines += ["", tr("Fundamentals (FMP)") + ":"]
        lines += [f"{tr(k)}: {'-' if v is None else v}" for k, v in fmp]
    if grades:
        lines += ["", tr("Analyst grades (FMP)") + ":"]
        lines += [f"  {g}" for g in grades]
    lines += ["", tr("Flags") + ":"]
    lines += [f"  - {tr(f)}" for f in flags] or [f"  {tr('None')}"]
    lines += ["", tr("Key takeaways") + ":"]
    lines += [f"  - {tr(k, **kw)}" for k, kw in notes]
    lines += ["", tr("Rule-based flags only, not financial advice.")]
    return "\n".join(lines)


ANALYSIS_JS = """
(function(){
var box=document.getElementById('analysis');if(!box)return;
fetch('/analysis?ticker='+encodeURIComponent(box.dataset.ticker)).then(function(x){return x.json();})
.then(function(d){box.value=d.text||d.error;}).catch(function(e){box.value=String(e);});
})();
"""


def online_panel(ticker):
    if not ticker:
        return ""
    tabs = "".join(f'<button type="button" data-r="{r}">{r}</button>' for r in ONLINE_RANGES)
    return (f'<style>{ONLINE_CSS}</style>'
            f'<div class="online" id="online" dir="ltr" data-ticker="{html.escape(ticker)}">'
            f'<div class="otabs">{tabs}</div><p class="oinfo"></p>'
            f'<svg viewBox="0 0 620 330"></svg></div><script>{ONLINE_JS}</script>')


def chart_form(ticker, days):
    form = (f'<form method="get" action="/chart">'
            f'<label>{html.escape(tr("Ticker"))}<input type="text" name="ticker" '
            f'value="{html.escape(ticker)}" style="text-transform:uppercase" required></label>'
            f'<label>{html.escape(tr("Last N trading days"))}<input type="number" name="days" '
            f'min="1" max="{CHART_MAX_DAYS}" value="{days}"></label>'
            f'<button class="btn" type="submit">{html.escape(tr("Chart"))}</button></form>')
    analysis = ""
    online = ""
    if ticker:
        online = f'<section class="card chart-online" aria-label="{html.escape(tr("Chart"))}">{online_panel(ticker)}</section>'
        analysis = (f'<section class="card chart-analysis"><label for="analysis">'
                    f'{html.escape(tr("Online analysis"))}</label>'
                    f'<textarea id="analysis" readonly data-ticker="{html.escape(ticker)}" '
                    f'aria-label="{html.escape(tr("Online analysis"))}">'
                    f'{html.escape(tr("Loading analysis..."))}</textarea></section>'
                    f'<script>{ANALYSIS_JS}</script>')
    return (f'<div class="chart-workspace"><section class="card chart-controls">{form}</section>'
            f'{online}{analysis}</div>')
def chart_page(analyses, db, query):
    ticker = (query.get("ticker", [""])[0] or "").strip().upper()
    raw_days = (query.get("days", [""])[0] or "").strip()
    error, days = "", CHART_DEFAULT_DAYS
    if raw_days:
        try:
            days = int(raw_days)
            if not 1 <= days <= CHART_MAX_DAYS:
                raise ValueError
        except ValueError:
            error, days = (tr("Days must be a whole number from 1 to {max}.",
                              max=CHART_MAX_DAYS), CHART_DEFAULT_DAYS)
    head = (f'<h2>{html.escape(tr("Chart"))}{" - " + html.escape(ticker) if ticker else ""}</h2>'
            f'<div class="card">{chart_form(ticker, days)}</div>')
    if error:
        return head + f'<div class="note err">{html.escape(error)}</div>'
    if not ticker:
        return head + f'<p class="desc">{html.escape(tr("Enter a ticker to chart."))}</p>'
    try:
        info, rows = chart_data(db, ticker, days)
    except duckdb.Error as e:
        return head + (f'<div class="note err">'
                       f'{html.escape(tr("Database error: {e}", e=e))}</div>')
    if info is None:
        return head + (f'<div class="note err">'
                       f'{html.escape(tr("The database has no price data."))}</div>')
    if not any(r["has"] for r in rows):
        extra = (tr(" It has {n} days outside this window.", n=info["total_days"])
                 if info["total_days"] else tr(" The ticker is not in the database."))
        msg = tr("No data for {t} between {a} and {b}.", t=ticker,
                 a=dmy(info["first"]), b=dmy(info["last"]))
        return head + f'<div class="note err">{html.escape(msg + extra)}</div>'
    shown = sum(r["has"] for r in rows)
    title = " &middot; ".join(html.escape(str(p)) for p in
                              (info["name"], info["exchange"],
                               i18n.value_text("type", info["type"]) or info["type"]) if p)
    note = ""
    if shown < len(rows):
        note = ('<div class="note">' + html.escape(tr(
            "{k} of the last {n} trading days have no data for {t} (shown shaded).",
            k=len(rows) - shown, n=len(rows), t=ticker)) + '</div>')
    span = tr("{a} to {b}", a=dmy(info["first"]), b=dmy(info["last"]))
    count = tr("last {n} trading days in the database ({k} with data)", n=len(rows), k=shown)
    return (head + f'<p class="desc">{title}<br>{html.escape(span)} &middot; '
            f'{html.escape(count)}</p>'
            + note + '<section class="chart-section"><div class="chart-plot">' + chart_svg(rows) + '</div></section>' + chart_legend() + chart_table(rows))


# --------------------------------------------------------------------------
# Symbol comparison (selected_symbols table + multi-symbol chart)
# --------------------------------------------------------------------------
SYMBOL_COMPARISON_MAX = max(1, int(app_config.get("symbol_comparison.max_symbols", 10)))
SYMBOL_COLORS = [
    "#2563eb", "#dc2626", "#16a34a", "#d97706", "#9333ea",
    "#0891b2", "#db2777", "#4f46e5", "#65a30d", "#0f172a",
]


def _connect_db(db, read_only=True):
    for i in range(10):
        try:
            return duckdb.connect(db, read_only=read_only)
        except duckdb.ConnectionException:
            if i == 9:
                raise
            time.sleep(0.05)


def _ensure_selected_table(con):
    con.execute("""
        CREATE TABLE IF NOT EXISTS selected_symbols (
            ticker   VARCHAR PRIMARY KEY,
            added_at TIMESTAMP NOT NULL DEFAULT now()
        )
    """)


def selected_symbols_rows(db):
    con = _connect_db(db, read_only=True)
    try:
        has = con.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'selected_symbols'"
        ).fetchone()[0]
        if not has:
            return []
        rows = con.execute("""
            SELECT s.ticker, sec.name, sec.exchange_code, sec.security_type, s.added_at,
                   lp.close, lp.volume, lp.trade_date
            FROM selected_symbols s
            LEFT JOIN securities sec ON sec.ticker = s.ticker
            LEFT JOIN (
                SELECT ticker, close, volume, trade_date,
                       ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY trade_date DESC) AS rn
                FROM v_adjusted_prices
            ) lp ON lp.ticker = s.ticker AND lp.rn = 1
            ORDER BY s.added_at, s.ticker
        """).fetchall()
    finally:
        con.close()
    return [
        {"ticker": r[0], "name": r[1], "exchange": r[2], "type": r[3],
         "added_at": r[4], "close": r[5], "volume": r[6], "trade_date": r[7]}
        for r in rows
    ]


def add_selected_symbol(db, ticker):
    t = (ticker or "").strip().upper()
    if not t:
        return tr("Enter a ticker.")
    with RUN_LOCK:
        con = _connect_db(db, read_only=False)
        try:
            _ensure_selected_table(con)
            count = con.execute("SELECT count(*) FROM selected_symbols").fetchone()[0]
            if count >= SYMBOL_COMPARISON_MAX:
                return tr("Maximum of {max} selected symbols reached.", max=SYMBOL_COMPARISON_MAX)
            exists = con.execute(
                "SELECT 1 FROM selected_symbols WHERE ticker = ?", [t]).fetchone()
            if exists:
                return tr("{t} is already in the selected symbols table.", t=t)
            in_sec = con.execute(
                "SELECT 1 FROM securities WHERE ticker = ?", [t]).fetchone()
            if not in_sec:
                return tr("Ticker {t} was not found in the database.", t=t)
            con.execute("INSERT INTO selected_symbols (ticker) VALUES (?)", [t])
        finally:
            con.close()
    return ""


def delete_selected_symbol(db, ticker):
    t = (ticker or "").strip().upper()
    if not t:
        return tr("Select a ticker to delete.")
    with RUN_LOCK:
        con = _connect_db(db, read_only=False)
        try:
            _ensure_selected_table(con)
            con.execute("DELETE FROM selected_symbols WHERE ticker = ?", [t])
        finally:
            con.close()
    return ""


def symbol_comparison_data(db, rows, days):
    tickers = [r["ticker"] for r in rows]
    if not tickers:
        return [], []
    con = _connect_db(db, read_only=True)
    try:
        slots = [r[0] for r in con.execute(
            "SELECT trade_date FROM trading_days ORDER BY trade_date DESC LIMIT ?",
            [days]).fetchall()][::-1]
        if not slots:
            return [], []
        ph = ", ".join("?" * len(tickers))
        recs = con.execute(f"""
            SELECT ticker, trade_date, close, volume
            FROM v_adjusted_prices
            WHERE ticker IN ({ph}) AND trade_date BETWEEN ? AND ?
            ORDER BY trade_date
        """, [*tickers, slots[0], slots[-1]]).fetchall()
    finally:
        con.close()
    by_ticker = {t: {} for t in tickers}
    for t, td, cl, vol in recs:
        by_ticker.setdefault(t, {})[td] = (cl, vol)
    series = []
    for idx, r in enumerate(rows):
        t = r["ticker"]
        series.append({
            "ticker": t,
            "name": r["name"],
            "color": SYMBOL_COLORS[idx % len(SYMBOL_COLORS)],
            "points": by_ticker.get(t, {}),
        })
    return slots, series


def symbol_comparison_svg(slots, series):
    W, H = 980, 520
    L, R, T = 76, 20, 16
    price_h, vol_top, vol_h = 310, 356, 104
    inner = W - L - R
    n = len(slots)
    slot = inner / n
    all_closes = [
        cl for s in series for d in slots
        if d in s["points"] and (cl := s["points"][d][0]) is not None
    ]
    if not all_closes:
        return ""
    lo, hi = min(all_closes), max(all_closes)
    pad = (hi - lo) * 0.06 or max(abs(hi) * 0.02, 0.01)
    lo, hi = lo - pad, hi + pad
    ticks, step = _nice_ticks(lo, hi)
    all_vols = [
        vol for s in series for d in slots
        if d in s["points"] and (vol := s["points"][d][1]) is not None
    ]
    vmax = max(all_vols) if all_vols else 1
    vmax = vmax or 1

    def y(v):
        return T + price_h * (1 - (v - lo) / (hi - lo))

    def vy(v):
        return vol_top + vol_h - vol_h * (v or 0) / vmax

    def x(i):
        return L + slot * (i + 0.5)

    out = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" '
           f'style="direction:ltr;background:#fff;border:1px solid var(--line);border-radius:10px">']
    for t in ticks:
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}" '
                   f'stroke="#e5e7eb"/><text x="{L - 8}" y="{y(t) + 4:.1f}" font-size="11" '
                   f'text-anchor="end" fill="#6b7280">{_price_text(t, step)}</text>')
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{vol_top + vol_h}" y2="{vol_top + vol_h}" '
               f'stroke="#9ca3af"/>')
    out.append(f'<text x="{L - 8}" y="{vol_top + 10}" font-size="11" text-anchor="end" '
               f'fill="#6b7280">{_short_num(vmax)}</text>'
               f'<text x="{L - 8}" y="{vol_top + vol_h}" font-size="11" text-anchor="end" '
               f'fill="#6b7280">0</text>')
    every = max(1, math.ceil(n / 9))
    for i, d in enumerate(slots):
        if i % every == 0 or i == n - 1:
            out.append(f'<text x="{x(i):.1f}" y="{vol_top + vol_h + 18}" font-size="11" '
                       f'text-anchor="middle" fill="#6b7280">{dmy(d)}</text>')

    first_close = {}
    for s in series:
        for d in slots:
            if d in s["points"] and s["points"][d][0] is not None:
                first_close[s["ticker"]] = s["points"][d][0]
                break

    for s in series:
        pts = [(x(i), y(s["points"][d][0])) for i, d in enumerate(slots)
               if d in s["points"] and s["points"][d][0] is not None]
        if len(pts) > 1:
            out.append('<polyline fill="none" stroke="%s" stroke-width="2" points="%s"/>'
                       % (s["color"], " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)))
        elif len(pts) == 1:
            out.append(f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3" fill="{s["color"]}"/>')
        vpts = [(x(i), vy(s["points"][d][1])) for i, d in enumerate(slots)
                if d in s["points"] and s["points"][d][1] is not None]
        if len(vpts) > 1:
            out.append('<polyline fill="none" stroke="%s" stroke-width="1.6" opacity=".85" points="%s"/>'
                       % (s["color"], " ".join(f"{a:.1f},{b:.1f}" for a, b in vpts)))
        elif len(vpts) == 1:
            out.append(f'<circle cx="{vpts[0][0]:.1f}" cy="{vpts[0][1]:.1f}" r="2.5" fill="{s["color"]}"/>')

    for i, d in enumerate(slots):
        lines = [dmy(d)]
        for s in series:
            if d in s["points"]:
                cl, vol = s["points"][d]
                c0 = first_close.get(s["ticker"])
                pct = f" ({(cl / c0 - 1) * 100:+.2f}%)" if c0 and cl is not None else ""
                c_txt = f"{cl:,.2f}{pct}" if cl is not None else "—"
                v_txt = f"{vol:,.0f}" if vol is not None else "—"
                lines.append(f'{s["ticker"]}: {tr("Close")} {c_txt} | {tr("Volume")} {v_txt}')
        if len(lines) > 1:
            tip = html.escape("\n".join(lines))
            out.append(f'<rect x="{x(i) - slot / 2:.1f}" y="{T}" width="{slot:.1f}" '
                       f'height="{vol_top + vol_h - T}" fill="transparent"><title>{tip}</title></rect>')
    out.append("</svg>")
    return "".join(out)


def symbol_comparison_legend(series):
    def line_sw(color):
        return (f'<svg width="26" height="10"><line x1="0" x2="26" y1="5" y2="5" '
                f'stroke="{color}" stroke-width="2.5"/></svg>')
    items = []
    for s in series:
        label = s["ticker"] + (f' ({s["name"]})' if s.get("name") else "")
        items.append((line_sw(s["color"]), label))
    items.append(("", tr("Upper: Close price line")))
    items.append(("", tr("Bottom bars: volume (shares) line")))
    return ('<div class="card chart-legend" style="display:flex;flex-wrap:wrap;gap:8px 22px;'
            'align-items:center;margin-top:10px;font-size:12px">'
            + "".join(
                f'<span style="display:inline-flex;gap:6px;align-items:center">{sw}'
                f'{html.escape(txt)}</span>' if sw
                else f'<span style="color:var(--muted)">{html.escape(txt)}</span>'
                for sw, txt in items)
            + '</div>')


def symbol_comparison_page(db, query):
    raw_days = (query.get("days", [""])[0] or "").strip()
    err = (query.get("err", [""])[0] or "").strip()
    days = CHART_DEFAULT_DAYS
    if raw_days:
        try:
            days = int(raw_days)
            if not 1 <= days <= CHART_MAX_DAYS:
                raise ValueError
        except ValueError:
            err = err or tr("Days must be a whole number from 1 to {max}.", max=CHART_MAX_DAYS)
            days = CHART_DEFAULT_DAYS

    try:
        rows = selected_symbols_rows(db)
    except duckdb.Error as e:
        return (f'<h2>{html.escape(tr("Symbol comparison"))}</h2>'
                f'<div class="note err">{html.escape(tr("Database error: {e}", e=e))}</div>')

    at_limit = len(rows) >= SYMBOL_COMPARISON_MAX
    add_form = (
        f'<form method="post" action="/symbol-comparison/add" '
        f'style="display:flex;gap:10px;align-items:end;flex-wrap:wrap">'
        f'<input type="hidden" name="days" value="{days}">'
        f'<label style="min-width:150px">{html.escape(tr("Add ticker"))}'
        f'<input type="text" name="ticker" placeholder="AAPL" '
        f'style="text-transform:uppercase"{" disabled" if at_limit else ""} required></label>'
        f'<button class="btn" type="submit"{" disabled" if at_limit else ""}>'
        f'{html.escape(tr("Add"))}</button>'
        f'</form>'
    )
    del_options = "".join(
        f'<option value="{html.escape(r["ticker"])}">{html.escape(r["ticker"])}</option>'
        for r in rows
    )
    empty_opt = f'<option value="">{html.escape(tr("None"))}</option>'
    del_form = (
        f'<form method="post" action="/symbol-comparison/delete" '
        f'style="display:flex;gap:10px;align-items:end;flex-wrap:wrap">'
        f'<input type="hidden" name="days" value="{days}">'
        f'<label style="min-width:150px">{html.escape(tr("Delete ticker"))}'
        f'<select name="ticker" style="width:100%;padding:6px 8px;border:1px solid #cbd5e1;'
        f'border-radius:6px;font:inherit;margin-top:3px"{" disabled" if not rows else ""}>'
        f'{del_options or empty_opt}'
        f'</select></label>'
        f'<button class="btn alt" type="submit"{" disabled" if not rows else ""}>'
        f'{html.escape(tr("Delete"))}</button>'
        f'</form>'
    )
    days_form = (
        f'<form method="get" action="/symbol-comparison" '
        f'style="display:flex;gap:10px;align-items:end;flex-wrap:wrap">'
        f'<label style="min-width:150px">{html.escape(tr("Last N trading days"))}'
        f'<input type="number" name="days" min="1" max="{CHART_MAX_DAYS}" value="{days}"></label>'
        f'<button class="btn" type="submit">{html.escape(tr("Chart"))}</button>'
        f'</form>'
    )
    controls = (
        f'<div class="card" style="display:flex;gap:20px;flex-wrap:wrap;align-items:end;'
        f'justify-content:space-between">'
        f'{add_form}{del_form}{days_form}'
        f'</div>'
    )
    head = (
        f'<h2>{html.escape(tr("Symbol comparison"))}</h2>'
        f'<p class="desc">{html.escape(tr("Selected symbols: {n} / {max}", n=len(rows), max=SYMBOL_COMPARISON_MAX))}</p>'
        f'{controls}'
    )
    if err:
        head += f'<div class="note err">{html.escape(err)}</div>'

    if not rows:
        return head + f'<div class="note">{html.escape(tr("No symbols selected yet. Add a ticker above."))}</div>'

    table_rows = []
    for idx, r in enumerate(rows):
        color = SYMBOL_COLORS[idx % len(SYMBOL_COLORS)]
        t = r["ticker"]
        swatch = (f'<span style="display:inline-block;width:12px;height:12px;'
                  f'background:{color};border-radius:2px;margin-inline-end:6px;'
                  f'vertical-align:middle"></span>')
        t_link = (f'{swatch}<a href="/chart?ticker={quote(t)}&days={days}" target="_blank" '
                  f'title="{html.escape(tr("Open the chart in a new tab"))}">'
                  f'{html.escape(t)}</a>')
        tp = r["type"] or ""
        tp_badge = (f'<span class="badge {html.escape(tp.lower())}">'
                    f'{html.escape(i18n.value_text("type", tp) or tp)}</span>' if tp else "—")
        cl = f'{r["close"]:,.2f}' if r["close"] is not None else "—"
        vol = f'{r["volume"]:,.0f}' if r["volume"] is not None else "—"
        dt = dmy(r["trade_date"]) if r["trade_date"] else "—"
        added = r["added_at"].strftime("%d/%m/%Y %H:%M") if r["added_at"] else "—"
        del_btn = (
            f'<form method="post" action="/symbol-comparison/delete" style="margin:0">'
            f'<input type="hidden" name="ticker" value="{html.escape(t)}">'
            f'<input type="hidden" name="days" value="{days}">'
            f'<button class="btn alt" type="submit" style="padding:4px 10px;font-size:12px">'
            f'{html.escape(tr("Delete"))}</button></form>'
        )
        table_rows.append(
            f'<tr><td class="l">{t_link}</td>'
            f'<td class="l name">{html.escape(r["name"] or "—")}</td>'
            f'<td class="l">{html.escape(r["exchange"] or "—")}</td>'
            f'<td class="l">{tp_badge}</td>'
            f'<td>{cl}</td><td>{vol}</td><td>{html.escape(dt)}</td>'
            f'<td>{html.escape(added)}</td><td>{del_btn}</td></tr>'
        )
    table_html = (
        f'<div class="wrap"><table><thead><tr>'
        f'<th class="l">{html.escape(tr("Ticker"))}</th>'
        f'<th class="l">{html.escape(tr("Name"))}</th>'
        f'<th class="l">{html.escape(tr("Exchange"))}</th>'
        f'<th class="l">{html.escape(tr("Type"))}</th>'
        f'<th>{html.escape(tr("Close"))}</th>'
        f'<th>{html.escape(tr("Volume"))}</th>'
        f'<th>{html.escape(tr("Date"))}</th>'
        f'<th>{html.escape(tr("Added"))}</th>'
        f'<th>{html.escape(tr("Action"))}</th>'
        f'</tr></thead><tbody>{"".join(table_rows)}</tbody></table></div>'
    )

    try:
        slots, series = symbol_comparison_data(db, rows, days)
    except duckdb.Error as e:
        return head + table_html + f'<div class="note err">{html.escape(tr("Database error: {e}", e=e))}</div>'

    svg = symbol_comparison_svg(slots, series) if slots else ""
    if not svg:
        return head + table_html + f'<div class="note">{html.escape(tr("No price data for the selected symbols in this window."))}</div>'

    span = tr("{a} to {b}", a=dmy(slots[0]), b=dmy(slots[-1]))
    chart_title = (f'<h3 class="chart-section-title" style="margin-top:18px">'
                   f'{html.escape(tr("Symbol comparison"))} &middot; '
                   f'{html.escape(span)} &middot; '
                   f'{html.escape(tr("{n} trading days", n=len(slots)))}</h3>')
    return (head + table_html + chart_title
            + '<section class="chart-section"><div class="chart-plot">' + svg + '</div></section>'
            + symbol_comparison_legend(series))



# --------------------------------------------------------------------------
# Server
# --------------------------------------------------------------------------
def lan_addresses():
    """IPv4 addresses of this machine that other computers can reach."""
    import socket
    found = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in found if not ip.startswith(("127.", "169.254.")))


def serve(analyses, build_parser, run_analysis, db, port, command=None,
          host="127.0.0.1", open_browser=True):
    if command and command not in analyses:
        command = None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt_, *a):      # keep the console quiet
            pass

        def send(self, status, body, ctype="text/html; charset=utf-8", extra=None):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            if getattr(self, "set_cookie", None):
                self.send_header("Set-Cookie", self.set_cookie)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query, keep_blank_values=True)
            chosen = (query.pop("lang", [""])[0] or "").lower()
            cookie_lang = ""
            for part in (self.headers.get("Cookie") or "").split(";"):
                key, _, value = part.strip().partition("=")
                if key == "lang":
                    cookie_lang = value
            i18n.CTX.lang = (chosen if chosen in i18n.LANGS else
                             cookie_lang if cookie_lang in i18n.LANGS else DEFAULT_LANG)
            self.set_cookie = (f"lang={chosen}; Path=/; Max-Age=31536000; SameSite=Lax"
                               if chosen in i18n.LANGS else None)
            show_all = query.pop("all", None) is not None
            path = url.path
            i18n.CTX.path = path
            i18n.CTX.qs = urlencode([(k, v) for k, vs in query.items() for v in vs]
                                    + ([("all", "1")] if show_all else []))
            try:
                if path == "/favicon.ico":
                    self.send_response(204)
                    self.end_headers()
                elif path == "/":
                    self.send(200, page(analyses, None, db, home_page(analyses, db), "Home"))
                elif path == "/online":
                    ticker = (query.get("ticker", [""])[0] or "").strip().upper()
                    rng = (query.get("range", ["1D"])[0] or "1D").upper()
                    if not ticker or rng not in ONLINE_RANGES:
                        self.send(400, json.dumps({"error": "bad ticker or range"}),
                                  "application/json")
                    else:
                        try:
                            data = online_data(ticker, rng)
                        except Exception as e:      # network / Yahoo problems
                            data = {"error": f"Online data failed: {e}"}
                        self.send(200, json.dumps(data), "application/json")
                elif path == "/analysis":
                    ticker = (query.get("ticker", [""])[0] or "").strip().upper()
                    try:
                        data = {"text": analysis_text(ticker)}
                    except Exception as e:      # no history, network / Yahoo problems
                        data = {"error": tr("Analysis failed: {e}", e=e)}
                    self.send(200, json.dumps(data), "application/json")
                elif path == "/chart":
                    self.send(200, page(analyses, "chart", db,
                                        chart_page(analyses, db, query), tr("Chart")))
                elif path == "/symbol-comparison":
                    self.send(200, page(analyses, "symbol-comparison", db,
                                        symbol_comparison_page(db, query), tr("Symbol comparison")))
                elif path.startswith("/a/") and path.endswith(".csv") and path[3:-4] in analyses:
                    name = path[3:-4]
                    sub = subparser_of(build_parser, name)
                    result, _, _ = run_query(build_parser, run_analysis, db, name, sub, query)
                    if isinstance(result, str):
                        self.send(400, result, "text/plain; charset=utf-8")
                    else:
                        self.send(200, result.to_csv(index=False), "text/csv; charset=utf-8",
                                  {"Content-Disposition": f'attachment; filename="{name}.csv"'})
                elif path.startswith("/a/") and path[3:] in analyses:
                    name = path[3:]
                    body = analysis_page(analyses, build_parser, run_analysis, db, name,
                                         query, show_all)
                    self.send(200, page(analyses, name, db, body,
                                        i18n.analysis_title(name, analyses[name][0])[0]))
                else:
                    self.send(404, page(analyses, None, db,
                                        f'<h2>{html.escape(tr("Not found"))}</h2>'
                                        f'<p><a href="/">{html.escape(tr("Back home"))}</a></p>',
                                        tr("Not found")))
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:                # show the problem instead of a blank page
                self.send(500, page(analyses, None, db,
                                    f'<div class="note err">'
                                    f'{html.escape(tr("Internal error: {e}", e=repr(e)))}'
                                    f'</div>', "Error"))

        def do_POST(self):
            url = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else ""
            form = parse_qs(body, keep_blank_values=True)
            cookie_lang = ""
            for part in (self.headers.get("Cookie") or "").split(";"):
                key, _, value = part.strip().partition("=")
                if key == "lang":
                    cookie_lang = value
            i18n.CTX.lang = cookie_lang if cookie_lang in i18n.LANGS else DEFAULT_LANG
            days = (form.get("days", [""])[0] or "").strip()
            ticker = (form.get("ticker", [""])[0] or "").strip().upper()
            err = ""
            if url.path == "/symbol-comparison/add":
                err = add_selected_symbol(db, ticker)
            elif url.path == "/symbol-comparison/delete":
                err = delete_selected_symbol(db, ticker)
            else:
                self.send(404, "Not found", "text/plain; charset=utf-8")
                return
            params = []
            if days:
                params.append(("days", days))
            if err:
                params.append(("err", err))
            loc = "/symbol-comparison" + (f"?{urlencode(params)}" if params else "")
            self.send_response(303)
            self.send_header("Location", loc)
            self.end_headers()

    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as e:
        raise SystemExit(f"Cannot listen on port {port}: {e}. Use --port to pick another.")
    url = f"http://localhost:{port}/" + (f"a/{command}" if command else "")
    print(f"Serving on {url}  (database {db}; Ctrl+C to stop)")
    if host != "127.0.0.1":
        print("LAN access ON: anyone on your network can read the data and run the "
              "analyses (read-only, no login). Reach it at:")
        for ip in lan_addresses():
            print(f"    http://{ip}:{port}/")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
