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
import math
import numbers
import re
import threading
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlparse

import duckdb

import analyze_i18n as i18n
import app_config
from analyze_i18n import T as tr

RUN_LOCK = threading.Lock()   # run_analysis() prints; keep stdout capture per request

PCT_SIGNED = {"growth_pct", "fall_pct", "rise_pct", "net_pct", "ret1", "ret2", "ret3", "ret_5d", "day_chg",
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
.legend{color:var(--muted);font-size:12px;margin:8px 0 0}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-inline:10px 4px}
@media(max-width:800px){body{display:block}nav{position:static;width:auto;height:auto}}
td{unicode-bidi:plaintext}
html[dir=rtl] th,html[dir=rtl] td{text-align:left}
html[dir=rtl] th.l,html[dir=rtl] td.l{text-align:right}
nav .lang{display:flex;gap:6px;margin:0 20px 14px}
nav .lang a{display:inline-block;padding:3px 14px;border:1px solid #475569;border-radius:5px;font-size:12px}
nav .lang a.on{background:#3b82f6;color:#fff;border-color:#3b82f6}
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
    if col in ("growth_pct", "fall_pct", "rise_pct", "net_pct", "ret1", "ret2", "ret3", "ret_5d", "day_chg",
               "rs1", "rs2", "rs3", "trend_pct", "vol_chg_pct"):
        return "pos" if v > 0 else "neg" if v < 0 else ""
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
                   "high_day", "low_day")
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
            "last_day", "trade_date", "prev_trade_date", "signal", "high_day", "low_day"}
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
    items = [f'<a href="/"{on_home}>{html.escape(tr("Home"))}</a>',
             f'<a href="/chart"{on_chart}>{html.escape(tr("chart"))}'
             f'<small>{html.escape(tr("Price and volume chart of a symbol"))}</small></a>']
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
            f'<script>{JS}</script></body></html>')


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
    return ('<div class="card" style="display:flex;flex-wrap:wrap;gap:8px 22px;'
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
    return (f'<div class="wrap" style="margin-top:14px"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>'
            f'<p class="legend">{tr(CHART_NOTE)}</p>')


def chart_form(ticker, days):
    return (f'<form method="get" action="/chart" style="display:flex;gap:12px;'
            f'align-items:flex-end;flex-wrap:wrap">'
            f'<label>{html.escape(tr("Ticker"))}<input type="text" name="ticker" '
            f'value="{html.escape(ticker)}" style="text-transform:uppercase" required></label>'
            f'<label>{html.escape(tr("Last N trading days"))}<input type="number" name="days" '
            f'min="1" max="{CHART_MAX_DAYS}" value="{days}"></label>'
            f'<button class="btn" type="submit">{html.escape(tr("Chart"))}</button></form>')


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
            + note + chart_svg(rows) + chart_legend() + chart_table(rows))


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
                elif path == "/chart":
                    self.send(200, page(analyses, "chart", db,
                                        chart_page(analyses, db, query), tr("Chart")))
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
