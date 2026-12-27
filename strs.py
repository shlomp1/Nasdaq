"""
Short-Term Reversal Score (STRS) for the `reversal` and `reversal-detection` analyses.

STRS (0-100) grades the quality of a reversal; `confirm` (0-100) says how well it is
confirmed by price, trend and volume. Both are computed from the split-adjusted daily
prices in the database (up to one year back from the last day of the range):

  reversal strength 30   5-day return (27) + 21-day context (3)
  momentum / trend  25   price above SMA20 (7) / SMA50 (5), RSI (6), SMA20 (4) and
                         SMA50 (3) rising versus 5 days ago
  volume            15   last day's volume versus the average of the 20 days before
  upside left       15   distance from the highest high
  financial         10   Piotroski (4), Altman Z (3), current ratio (2), net margin (1)
                         from Financial Modeling Prep, fetched (and cached for 1 day)
                         for every symbol (`fmp.strs_top` > 0 limits it to the best N)
  risk              5    annualised volatility

A criterion whose data is unavailable (short history, no FMP data) is left out of the
maximum instead of scoring 0, so STRS = 100 x points / points available.
confirm = (momentum + volume + 5-day return points) / their available maximum.
"""
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import numpy as np
import pandas as pd

import app_config

CACHE_DIR = Path(__file__).with_name(".cache") / "fmp"
CACHE_SECONDS = 24 * 60 * 60
HISTORY_DAYS = 370                  # calendar days of prices read before the last day


def _table(x, steps):
    """Points of the first (limit, points) with x < limit; None for an unknown x."""
    if x is None or math.isnan(x):
        return None
    for limit, pts in steps:
        if x < limit:
            return pts
    return steps[-1][1]


def _rsi(close):
    if len(close) < 15:
        return None
    d = np.diff(close[-15:])
    gain, loss = np.clip(d, 0, None).mean(), np.clip(-d, 0, None).mean()
    return 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)


def _metrics(close, high, vol):
    """The inputs of the score for one symbol (fractions, None when not computable)."""
    n = len(close)
    last = close[-1]
    m = {"ret5": last / close[-6] - 1 if n >= 6 else None,
         "ret21": last / close[-22] - 1 if n >= 22 else None,
         "rsi": _rsi(close)}
    m["sma20"] = close[-20:].mean() if n >= 20 else None
    m["sma50"] = close[-50:].mean() if n >= 50 else None
    m["sma20_prev"] = close[-25:-5].mean() if n >= 25 else None
    m["sma50_prev"] = close[-55:-5].mean() if n >= 55 else None
    m["last"] = last
    avg_vol = vol[-21:-1].mean() if n >= 21 else 0
    m["vol_ratio"] = vol[-1] / avg_vol if avg_vol > 0 else None
    top = np.nanmax(high[-252:])
    m["from_high"] = (last / top - 1) * 100 if top > 0 else None
    m["vol_ann"] = (np.std(np.diff(close[-253:]) / close[-253:-1], ddof=1)
                    * math.sqrt(252) * 100) if n >= 22 else None
    return m


def _price_items(m):
    """{group: [(points, max) ...]} for every criterion that can be computed."""
    g = {"reversal": [], "momentum": [], "volume": [], "upside": [], "risk": []}
    r5, r21 = m["ret5"], m["ret21"]
    if r5 is not None:
        g["reversal"].append((_table(r5 * 100, [(0, 0), (1, 5), (3, 10), (5, 18),
                                                (8, 24), (math.inf, 27)]), 27))
        if r21 is not None:
            g["reversal"].append((0 if r5 < 0 else 3 if r21 < 0 else 2 if r21 <= .05 else 1, 3))
    last = m["last"]
    for key, pts in (("sma20", 7), ("sma50", 5)):
        if m[key] is not None:
            g["momentum"].append((pts if last > m[key] else 0, pts))
    if m["rsi"] is not None and not math.isnan(m["rsi"]):
        r = m["rsi"]
        g["momentum"].append((6 if 50 <= r < 60 else 5 if 60 <= r <= 70 else
                              3 if 45 <= r < 50 else 1 if 40 <= r < 45 else 0, 6))
    for key, pts in (("sma20", 4), ("sma50", 3)):
        if m[key] is not None and m[key + "_prev"] is not None:
            g["momentum"].append((pts if m[key] > m[key + "_prev"] else 0, pts))
    if m["vol_ratio"] is not None:
        g["volume"].append((_table(m["vol_ratio"], [(.5, 0), (.8, 3), (1.0, 6), (1.3, 9),
                                                    (2.0, 12), (math.inf, 15)]), 15))
    if m["from_high"] is not None:
        g["upside"].append((_table(-m["from_high"], [(3, 3), (7, 6), (15, 10), (25, 12),
                                                     (math.inf, 8)]), 15))
    if m["vol_ann"] is not None and not math.isnan(m["vol_ann"]):
        v = m["vol_ann"]
        g["risk"].append((5 if v <= 30 else 4 if v <= 50 else 3 if v <= 70 else
                          2 if v <= 100 else 0, 5))
    return g


def _financial_items(scores, ratios):
    """[(points, max)] from the FMP financial-scores and ratios-ttm rows."""
    items = []
    p, z = scores.get("piotroskiScore"), scores.get("altmanZScore")
    cr, nm = ratios.get("currentRatioTTM"), ratios.get("netProfitMarginTTM")
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)   # noqa: E731
    if num(p):
        items.append((4 if p >= 7 else 2 if p >= 5 else 0, 4))
    if num(z):
        items.append((3 if z > 2.99 else 2 if z >= 1.81 else 0, 3))
    if num(cr):
        items.append((2 if cr > 1.2 else 1 if cr >= .8 else 0, 2))
    if num(nm):
        items.append((1 if nm > 0 else 0, 1))
    return items


def fmp_get(endpoint, symbol):
    """Parsed JSON of one FMP endpoint (cached for 1 day, same files as the web analysis
    box), or None when there is no key, the endpoint is disabled or the call failed."""
    key = app_config.get("fmp.api_key")
    if not key or str(app_config.section("fmp.apis").get(endpoint, "enable")
                      ).strip().lower() == "disable":
        return None
    cache_file = CACHE_DIR / (re.sub(r"[^\w.^=-]", "_", f"{endpoint}_{symbol}") + ".json")
    try:
        if time.time() - cache_file.stat().st_mtime < CACHE_SECONDS:
            return json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        url = (f"https://financialmodelingprep.com/stable/{endpoint}"
               f"?{urlencode({'symbol': symbol, 'apikey': key})}")
        with urlopen(url, timeout=float(app_config.get("fmp.timeout_seconds", 10))) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return data


def _financial(symbol):
    def row(endpoint):
        data = fmp_get(endpoint, symbol)
        return data[0] if isinstance(data, list) and data else {}
    return _financial_items(row("financial-scores"), row("ratios-ttm"))


def _ratio(items):
    pts = sum(p for p, _ in items)
    mx = sum(m for _, m in items)
    return pts, mx


def _score(m, fin):
    g = _price_items(m)
    g["financial"] = fin
    pts, mx = zip(*(_ratio(v) for v in g.values()))
    total = 100 * sum(pts) / sum(mx) if sum(mx) else None
    conf_items = g["momentum"] + g["volume"] + g["reversal"][:1]
    cp, cm = _ratio(conf_items)
    return total, 100 * cp / cm if cm else None


def sort_by_strs(df, top):
    """Best STRS first (ties: best confirm), the best `top` rows, ranks renumbered."""
    df = df.sort_values(["strs", "confirm"], ascending=False, na_position="last",
                        kind="stable").head(top).reset_index(drop=True)
    df["rank"] = range(1, len(df) + 1)
    return df


def classify(score):
    if score is None or pd.isna(score):
        return None
    return ("strong" if score >= 80 else "interesting" if score >= 70 else
            "watch" if score >= 60 else "weak" if score >= 50 else "rejected")


def add_strs(con, df, args):
    """`df` (one row per ticker) with the columns ret_21d, rsi, vol_ratio, strs, confirm,
    strs_class added (and ret_5d when missing). Row order is kept."""
    if df.empty:
        return df
    con.register("strs_tickers", pd.DataFrame({"ticker": df["ticker"].unique()}))
    try:
        hist = con.execute("""
            SELECT ticker, high, close, volume FROM v_adjusted_prices
            WHERE ticker IN (SELECT ticker FROM strs_tickers) AND close > 0
              AND trade_date BETWEEN ? AND ?
            ORDER BY ticker, trade_date
        """, [args.date_to - timedelta(days=HISTORY_DAYS), args.date_to]).df()
    finally:
        con.unregister("strs_tickers")

    metrics = {t: _metrics(g["close"].to_numpy(float), g["high"].to_numpy(float),
                           g["volume"].fillna(0).to_numpy(float))
               for t, g in hist.groupby("ticker", sort=False) if len(g) >= 2}
    price_only = {t: _score(m, [])[0] for t, m in metrics.items()}
    # financial quality for every symbol (2 API calls each, cached for 1 day)
    best = sorted((t for t, s in price_only.items() if s is not None),
                  key=lambda t: price_only[t], reverse=True)
    limit = int(app_config.get("fmp.strs_top", 0))
    best = best[:limit] if limit > 0 else best
    if best and app_config.get("fmp.api_key"):
        with ThreadPoolExecutor(min(len(best), 8)) as ex:
            fin = dict(zip(best, ex.map(_financial, best)))
    else:
        fin = {}

    rows = []
    for t, m in metrics.items():
        strs, confirm = _score(m, fin.get(t, []))
        pct = lambda x: None if x is None else round(x * 100, 2)   # noqa: E731
        rows.append({"ticker": t, "ret_5d_s": pct(m["ret5"]), "ret_21d": pct(m["ret21"]),
                     "rsi": None if m["rsi"] is None else round(m["rsi"], 1),
                     "vol_ratio": None if m["vol_ratio"] is None else round(m["vol_ratio"], 2),
                     "strs": strs, "confirm": confirm})
    cols = ["ticker", "ret_5d_s", "ret_21d", "rsi", "vol_ratio", "strs", "confirm"]
    sc = pd.DataFrame(rows, columns=cols)
    for c in ("strs", "confirm"):
        sc[c] = sc[c].astype(float).round().astype("Int64")
    sc["strs_class"] = sc["strs"].map(classify)
    out = df.merge(sc, on="ticker", how="left")
    if "ret_5d" not in out:
        out["ret_5d"] = out["ret_5d_s"]
    out = out.drop(columns="ret_5d_s")
    out.attrs = dict(df.attrs)
    return out
