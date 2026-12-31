"""
Run analyses on the DuckDB database built by load_csv_to_db.py.

Usage:
  python analyze.py list                                  # show available analyses
  python analyze.py top-investments                       # whole database, top 10
  python analyze.py top-investments --from 2026-12-10 --to 2026-12-14
  python analyze.py top-investments --top 25 --type stock etf --exchange NYSE Nasdaq
  python analyze.py top-investments --csv result.csv      # also save the result
  python analyze.py top-growth --from 2026-12-10 --to 2026-12-18
  python analyze.py top-growth --type stock --min-price 5 --min-days 4
  python analyze.py top-growth --raw-prices               # no split adjustment
  python analyze.py top-growth --full-range               # no missing days allowed
  python analyze.py splits                                # splits applied
  python analyze.py data-quality                          # rows and gaps per day
  python analyze.py screen                                # 9-criteria technical screen
  python analyze.py screen --sma 3 5 8 --momentum 3 5 8 --high-days 8   # short history
  python analyze.py screen --type stock --min-score 6 --csv screen.csv  # full metrics
  python analyze.py reversal --fall-days 10 --rise-days 5 --min-price 5   # fell Z..Y ago, rose since Y
  python analyze.py range-position --min-price 5 --signal recovering diving   # distance from range high/low
  python analyze.py reversal-detection --min-signals 3 --min-price 5      # 6 reversal signals

  python analyze.py --web                                 # browser UI on http://localhost:8081
  python analyze.py --web --lan                           # also reachable from the local network
  python analyze.py --web --lan --no-browser              # same, without opening a browser (service)
  python analyze.py screen --web --port 9000 --db other.duckdb   # open on `screen`

Common options (every analysis): --db FILE, --from DATE, --to DATE, --csv FILE.
Dates are inclusive; the default is the first/last day in the database.

Adding an analysis: write a function(con, args) -> DataFrame, optionally an
`add_args(parser)` for its own options, and register it with @analysis(...).

Install:  pip install duckdb pandas
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

import app_config
import strs

ANALYSES = {}   # name -> (description, function, add_args or None)


def analysis(name, description, add_args=None):
    def register(func):
        ANALYSES[name] = (description, func, add_args)
        return func
    return register


def in_clause(column, values):
    """('AND column IN (?, ?)', [values]) or ('', []) when no values given."""
    if not values:
        return "", []
    return f" AND {column} IN ({', '.join('?' * len(values))})", list(values)


# --------------------------------------------------------------------------
# Analyses
# --------------------------------------------------------------------------
def _base_args(p):
    """Options shared by every ranking analysis."""
    p.add_argument("--top", type=int, default=10, help="how many symbols (default 10)")
    p.add_argument("--type", nargs="+", metavar="TYPE", dest="types",
                   choices=["stock", "etf", "warrant", "right", "unit", "unknown"],
                   help="only these security types (default: all)")
    p.add_argument("--exchange", nargs="+", metavar="NAME", dest="exchanges",
                   help="only these exchanges, e.g. Nasdaq NYSE 'NYSE Arca' "
                        "(default: all)")


def _filter_args(p):
    """Options shared by the ranking analyses that sum or compare over the range."""
    _base_args(p)
    p.add_argument("--full-range", action="store_true",
                   help="only symbols with data on every trading day of the range "
                        "(default: symbols with missing days are ranked on the days "
                        "they have; the `missing` column shows how many are absent)")


@analysis("top-investments",
          "Top N symbols by total dollar value traded (sum of close x volume) "
          "between two dates",
          _filter_args)
def top_investments(con, args):
    type_sql, type_params = in_clause("security_type", args.types)
    exch_sql, exch_params = in_clause("exchange", args.exchanges)
    full_sql = "AND count(*) = ?" if args.full_range else ""
    full_params = [args.range_days] if args.full_range else []
    return con.execute(f"""
        SELECT row_number() OVER (ORDER BY sum(close * volume) DESC) AS rank,
               ticker, name, exchange, security_type AS type,
               round(sum(close * volume))             AS total_value_traded,
               sum(volume)                            AS total_shares,
               count(*)                               AS days,
               ? - count(*)                           AS missing,
               round(sum(close * volume) / nullif(sum(volume), 0), 2) AS avg_price,
               round(arg_max(close, trade_date), 4)   AS current_price
        FROM v_daily_prices
        WHERE trade_date BETWEEN ? AND ? {type_sql} {exch_sql}
        GROUP BY ticker, name, exchange, security_type
        HAVING sum(close * volume) > 0 {full_sql}
        ORDER BY total_value_traded DESC
        LIMIT ?
    """, [args.range_days, args.date_from, args.date_to, *type_params, *exch_params,
          *full_params, args.top]).df()


def _top_growth_args(p):
    _filter_args(p)
    p.add_argument("--min-days", type=int, default=2, metavar="N",
                   help="symbol needs at least N trading days with data in the "
                        "range (default 2, the minimum to measure growth)")
    p.add_argument("--min-price", type=float, default=0.0, metavar="USD",
                   help="ignore symbols whose first close is below this price "
                        "(default 0: no filter; use e.g. 1 to drop penny stocks)")
    p.add_argument("--raw-prices", action="store_true",
                   help="do not adjust for stock splits (default: prices are "
                        "adjusted with the active rows of the `splits` table)")


@analysis("top-growth",
          "Top N symbols by percentage growth of the split-adjusted closing "
          "price, from their first to their last day with data in the range",
          _top_growth_args)
def top_growth(con, args):
    type_sql, type_params = in_clause("security_type", args.types)
    exch_sql, exch_params = in_clause("exchange", args.exchanges)
    source = "v_daily_prices" if args.raw_prices else "v_adjusted_prices"
    full_sql = "AND days = ?" if args.full_range else ""
    full_params = [args.range_days] if args.full_range else []
    return con.execute(f"""
        WITH g AS (
            SELECT ticker, any_value(name) AS name, any_value(exchange) AS exchange,
                   any_value(security_type) AS type,
                   min(trade_date) AS first_day, max(trade_date) AS last_day,
                   arg_min(close, trade_date) AS first_close,
                   arg_max(close, trade_date) AS last_close,
                   count(*) AS days
            FROM {source}
            WHERE trade_date BETWEEN ? AND ? {type_sql} {exch_sql}
            GROUP BY ticker
        )
        SELECT row_number() OVER (ORDER BY growth_pct DESC) AS rank, *
        FROM (
            SELECT ticker, name, exchange, type, first_day, last_day, days,
                   ? - days AS missing,
                   round(first_close, 4) AS first_close,
                   round(last_close, 4) AS last_close,
                   round((last_close / first_close - 1) * 100, 2) AS growth_pct
            FROM g
            WHERE days >= ? AND first_close >= ? AND first_close > 0 {full_sql}
        )
        ORDER BY growth_pct DESC
        LIMIT ?
    """, [args.date_from, args.date_to, *type_params, *exch_params,
          args.range_days, max(args.min_days, 2), args.min_price, *full_params,
          args.top]).df()


@analysis("splits",
          "Stock splits applied to the prices: detected (heuristic) and manual, "
          "active or rejected")
def splits(con, args):
    return con.execute("""
        SELECT s.ticker, s.name, sp.trade_date, sp.source, sp.status,
               sp.factor, round(1 / sp.factor, 4) AS ratio_old_per_new
        FROM splits sp JOIN securities s USING (security_id)
        WHERE sp.trade_date BETWEEN ? AND ?
        ORDER BY sp.trade_date, s.ticker
    """, [args.date_from, args.date_to]).df()


@analysis("data-quality",
          "Per trading day: rows loaded, and symbols that have data on earlier "
          "and later days but not on this one (missing data)")
def data_quality(con, args):
    return con.execute("""
        WITH rng AS (SELECT security_id, min(trade_date) AS f, max(trade_date) AS l
                     FROM daily_prices GROUP BY security_id)
        SELECT t.trade_date,
               (SELECT count(*) FROM daily_prices d
                WHERE d.trade_date = t.trade_date)              AS rows,
               (SELECT count(*) FROM rng r
                WHERE t.trade_date > r.f AND t.trade_date < r.l
                  AND NOT EXISTS (SELECT 1 FROM daily_prices d
                                  WHERE d.security_id = r.security_id
                                    AND d.trade_date = t.trade_date)) AS gaps,
               (SELECT count(*) FROM securities)                AS securities_total
        FROM trading_days t
        WHERE t.trade_date BETWEEN ? AND ?
        ORDER BY t.trade_date
    """, [args.date_from, args.date_to]).df()


def _screen_args(p):
    _base_args(p)
    p.add_argument("--sma", type=int, nargs=3, default=[20, 50, 100], metavar="N",
                   help="three moving-average lengths in trading days, short to long "
                        "(default 20 50 100)")
    p.add_argument("--momentum", type=int, nargs=3, default=[20, 60, 120], metavar="N",
                   help="three return horizons in trading days (default 20 60 120)")
    p.add_argument("--benchmark", default="QQQ", metavar="TICKER",
                   help="index proxy for relative strength (default QQQ)")
    p.add_argument("--volume-days", type=int, default=20, metavar="N",
                   help="days for average volume and average dollar volume (default 20)")
    p.add_argument("--high-days", type=int, default=60, metavar="N",
                   help="days for the rolling high used for the breakout test (default 60)")
    p.add_argument("--near-high", type=float, default=5.0, metavar="PCT",
                   help="breakout passes when the close is within PCT%% of the high "
                        "(default 5)")
    p.add_argument("--atr-days", type=int, default=14, metavar="N",
                   help="ATR period in trading days (default 14)")
    p.add_argument("--max-atr", type=float, default=5.0, metavar="PCT",
                   help="volatility passes when ATR%% is at most PCT (default 5)")
    p.add_argument("--max-drawdown", type=float, default=20.0, metavar="PCT",
                   help="risk passes when the worst fall from a peak in the range is "
                        "at most PCT%% (default 20)")
    p.add_argument("--min-liquidity", type=float, default=1_000_000, metavar="USD",
                   help="liquidity passes when average daily close x volume is at "
                        "least USD (default 1,000,000)")
    p.add_argument("--up-days", type=int, default=20, metavar="N",
                   help="days used for the share of rising days (default 20)")
    p.add_argument("--min-up-pct", type=float, default=55.0, metavar="PCT",
                   help="consistency passes when at least PCT%% of those days rose "
                        "and the 5-day return is positive (default 55)")
    p.add_argument("--min-score", type=int, default=0, metavar="N",
                   help="only symbols that pass at least N criteria (default 0)")


@analysis("screen",
          "Technical screen with 9 criteria (trend, momentum, relative strength, "
          "volume, breakout, volatility, risk, liquidity, consistency) on "
          "split-adjusted prices, as of the last day of the range",
          _screen_args)
def screen(con, args):
    a1, a2, a3 = args.sma
    m1, m2, m3 = args.momentum
    V, H, A, U = args.volume_days, args.high_days, args.atr_days, args.up_days
    sma = ", ".join(
        f"CASE WHEN count(*) >= {n} THEN avg(close) FILTER (WHERE rn <= {n}) END "
        f"AS sma{i}" for i, n in enumerate((a1, a2, a3), 1))
    ret = ", ".join(
        f"CASE WHEN count(*) > {n} THEN max(close) FILTER (WHERE rn = 1) / "
        f"max(close) FILTER (WHERE rn = {n + 1}) - 1 END AS ret{i}"
        for i, n in enumerate((m1, m2, m3), 1))
    df = con.execute(f"""
        WITH p AS (
            SELECT ticker, name, exchange, security_type, trade_date, close, high,
                   volume, up,
                   row_number() OVER (PARTITION BY ticker ORDER BY trade_date DESC) AS rn,
                   close / max(close) OVER (PARTITION BY ticker ORDER BY trade_date
                                            ROWS UNBOUNDED PRECEDING) - 1 AS dd,
                   greatest(high - low, abs(high - prev), abs(low - prev)) AS tr
            FROM (SELECT *, lag(close) OVER (PARTITION BY ticker ORDER BY trade_date)
                            AS prev,
                         close > lag(close) OVER (PARTITION BY ticker ORDER BY trade_date)
                            AS up
                  FROM v_adjusted_prices WHERE trade_date BETWEEN ? AND ?)
        )
        SELECT ticker, any_value(name) AS name, any_value(exchange) AS exchange,
               any_value(security_type) AS type, count(*) AS history,
               max(close) FILTER (WHERE rn = 1) AS close,
               {sma}, {ret},
               CASE WHEN count(*) > 5 THEN max(close) FILTER (WHERE rn = 1) /
                    max(close) FILTER (WHERE rn = 6) - 1 END AS ret_5d,
               max(close) FILTER (WHERE rn = 1) / max(close) FILTER (WHERE rn = 2) - 1
                    AS day_chg,
               CASE WHEN count(*) > {V} THEN max(volume) FILTER (WHERE rn = 1) /
                    nullif(avg(volume) FILTER (WHERE rn BETWEEN 2 AND {V + 1}), 0)
                    END AS vol_ratio,
               CASE WHEN count(*) >= {H} THEN max(close) FILTER (WHERE rn = 1) /
                    max(high) FILTER (WHERE rn <= {H}) - 1 END AS dist_high,
               CASE WHEN count(*) > {A} THEN avg(tr) FILTER (WHERE rn <= {A}) /
                    max(close) FILTER (WHERE rn = 1) END AS atr_pct,
               CASE WHEN count(*) >= 2 THEN min(dd) END AS max_dd,
               CASE WHEN count(*) >= {V} THEN
                    avg(close * volume) FILTER (WHERE rn <= {V}) END AS liquidity,
               CASE WHEN count(*) > {U} THEN
                    count(*) FILTER (WHERE rn <= {U} AND up) * 1.0 / {U} END AS up_pct
        FROM p
        GROUP BY ticker
        HAVING max(trade_date) = ?          -- needs a price on the last day
    """, [args.date_from, args.date_to, args.date_to]).df()

    # percentages
    for c in ("ret1", "ret2", "ret3", "ret_5d", "day_chg", "dist_high", "atr_pct",
              "max_dd", "up_pct"):
        df[c] = df[c] * 100
    bench = df[df.ticker == args.benchmark.upper()]
    if bench.empty:
        print(f"Note: benchmark {args.benchmark} has no data on {args.date_to}; "
              f"relative strength cannot be computed.")
        for i in (1, 2, 3):
            df[f"rs{i}"] = float("nan")
    else:
        for i in (1, 2, 3):
            df[f"rs{i}"] = df[f"ret{i}"] - bench[f"ret{i}"].iloc[0]

    if args.types:
        df = df[df.type.isin(args.types)]
    if args.exchanges:
        df = df[df.exchange.isin(args.exchanges)]
    df = df.reset_index(drop=True)

    def known(*cols):
        return df[list(cols)].notna().all(axis=1)

    def flag(cond, *cols):
        return cond.astype("boolean").mask(~known(*cols))

    f = pd.DataFrame(index=df.index)
    f["trend"] = flag((df.close > df.sma1) & (df.close > df.sma2) &
                      (df.close > df.sma3) & (df.sma1 > df.sma2) &
                      (df.sma2 > df.sma3), "close", "sma1", "sma2", "sma3")
    f["momentum"] = flag((df.ret1 > 0) & (df.ret2 > 0) & (df.ret3 > 0),
                         "ret1", "ret2", "ret3")
    f["rel_strength"] = flag((df.rs1 > 0) & (df.rs2 > 0) & (df.rs3 > 0),
                             "rs1", "rs2", "rs3")
    f["volume"] = flag((df.vol_ratio > 1) & (df.day_chg > 0), "vol_ratio", "day_chg")
    f["breakout"] = flag(df.dist_high >= -args.near_high, "dist_high")
    f["volatility"] = flag(df.atr_pct <= args.max_atr, "atr_pct")
    f["risk"] = flag(df.max_dd >= -args.max_drawdown, "max_dd")
    f["liquidity"] = flag(df.liquidity >= args.min_liquidity, "liquidity")
    f["consistency"] = flag((df.up_pct >= args.min_up_pct) & (df.ret_5d > 0),
                            "up_pct", "ret_5d")

    unknown = [c for c in f.columns if f[c].isna().all()]
    if unknown:
        print(f"Not computable with {args.range_days} trading days of history "
              f"(shorten the windows, e.g. --sma 3 5 8 --momentum 3 5 8): "
              f"{', '.join(unknown)}")

    df["passed"] = f.sum(axis=1).astype(int)
    df["computable"] = f.notna().sum(axis=1).astype(int)
    for c in f.columns:
        df["ok_" + c] = f[c].map({True: "Y", False: "N"}).fillna("-")
    df = df[df.passed >= args.min_score]
    df = df.sort_values(["passed", "computable", "ret1", "liquidity"],
                        ascending=False, na_position="last").head(args.top)
    df.insert(0, "rank", range(1, len(df) + 1))
    df = df.reset_index(drop=True)
    df.attrs["console"] = ["rank", "ticker", "name", "type", "close", "passed",
                           "computable", "ret1", "rs1", "vol_ratio", "dist_high",
                           "atr_pct", "max_dd", "liquidity",
                           *["ok_" + c for c in f.columns]]
    return df


def _sort_strs_arg(p):
    p.add_argument("--sort-strs", action="store_true",
                   help="rank by the STRS score (ties: confirmation score) instead of the "
                        "default order; --top is then applied after scoring")


def _reversal_args(p):
    _base_args(p)
    _sort_strs_arg(p)
    p.set_defaults(top=1_000_000)           # "all symbols" unless --top is given
    for a in p._actions:
        if a.dest == "top":
            a.help = "limit the list to the N strongest risers (default: all)"
    p.add_argument("--rise-days", type=int, default=5, metavar="Y",
                   help="Y: the price must have risen over the last Y trading days "
                        "(default 5)")
    p.add_argument("--fall-days", type=int, default=10, metavar="Z",
                   help="Z: before that, from Z to Y trading days ago, the price must "
                        "have fallen; Z must be greater than Y (default 10)")
    p.add_argument("--min-price", type=float, default=0.0, metavar="V",
                   help="V: the last close must be above this price (default 0)")


@analysis("reversal",
          "Symbols that fell from Z to Y trading days ago and have risen since "
          "(last Y days), with a last close above V; split-adjusted closes",
          _reversal_args)
def reversal(con, args):
    y, z = args.rise_days, args.fall_days
    if y < 1 or z <= y:
        raise ValueError("--rise-days (Y) must be at least 1 and --fall-days (Z) "
                         "greater than Y.")
    dates = [r[0] for r in con.execute(
        "SELECT trade_date FROM trading_days WHERE trade_date BETWEEN ? AND ? "
        "ORDER BY trade_date DESC", [args.date_from, args.date_to]).fetchall()]
    if len(dates) <= z:
        raise ValueError(f"Z = {z} trading days ago needs at least {z + 1} trading "
                         f"days in the range; it has {len(dates)}.")
    last, turn, start = dates[0], dates[y], dates[z]
    print(f"Closes compared: {start} (Z={z} days ago), {turn} (Y={y} days ago), "
          f"{last} (last day)")
    type_sql, type_params = in_clause("security_type", args.types)
    exch_sql, exch_params = in_clause("exchange", args.exchanges)
    df = con.execute(f"""
        SELECT row_number() OVER (ORDER BY rise_pct DESC) AS rank, *
        FROM (
            SELECT ticker, name, exchange, type, close_start, close_turn, close_last,
                   round((close_turn / close_start - 1) * 100, 2) AS fall_pct,
                   round((close_last / close_turn - 1) * 100, 2) AS rise_pct,
                   round((close_last / close_start - 1) * 100, 2) AS net_pct
            FROM (
                SELECT ticker, any_value(name) AS name, any_value(exchange) AS exchange,
                       any_value(security_type) AS type,
                       max(close) FILTER (WHERE trade_date = ?) AS close_start,
                       max(close) FILTER (WHERE trade_date = ?) AS close_turn,
                       max(close) FILTER (WHERE trade_date = ?) AS close_last
                FROM v_adjusted_prices
                WHERE trade_date IN (?, ?, ?) {type_sql} {exch_sql}
                GROUP BY ticker
                HAVING count(DISTINCT trade_date) = 3
            )
            WHERE close_start > 0 AND close_turn < close_start
              AND close_last > close_turn AND close_last > ?
        )
        ORDER BY rise_pct DESC
        LIMIT ?
    """, [start, turn, last, start, turn, last, *type_params, *exch_params,
          args.min_price, 1_000_000 if args.sort_strs else args.top]).df()
    df = strs.add_strs(con, df, args)
    return strs.sort_by_strs(df, args.top) if args.sort_strs else df


SIGNALS = ["near_high", "recovering", "bottoming", "diving"]


def _range_position_args(p):
    _base_args(p)
    p.add_argument("--signal", nargs="+", metavar="SIGNAL", dest="signals", choices=SIGNALS,
                   help="only these signals (default: all)")
    p.add_argument("--trend-days", type=int, default=5, metavar="N",
                   help="recent trend: the close is compared with the close N trading "
                        "days earlier (default 5)")
    p.add_argument("--min-drop", type=float, default=10.0, metavar="PCT",
                   help="a symbol counts as fallen when its close is at least PCT%% "
                        "below the high of the range; otherwise it is near_high "
                        "(default 10)")
    p.add_argument("--min-bounce", type=float, default=5.0, metavar="PCT",
                   help="a fallen symbol is recovering when its close is at least PCT%% "
                        "above the low of the range and the recent trend is up "
                        "(default 5)")
    p.add_argument("--min-price", type=float, default=0.0, metavar="USD",
                   help="the last close must be above this price (default 0)")


@analysis("range-position",
          "Distance of the last close from the high and the low of the range, with a "
          "signal: near_high, recovering, bottoming or diving (split-adjusted closes)",
          _range_position_args)
def range_position(con, args):
    n = args.trend_days
    if n < 1:
        raise ValueError("--trend-days must be at least 1.")
    type_sql, type_params = in_clause("security_type", args.types)
    exch_sql, exch_params = in_clause("exchange", args.exchanges)
    df = con.execute(f"""
        WITH p AS (
            SELECT ticker, name, exchange, security_type, trade_date, close,
                   row_number() OVER (PARTITION BY ticker ORDER BY trade_date DESC) AS rn
            FROM v_adjusted_prices
            WHERE trade_date BETWEEN ? AND ? AND close > 0 {type_sql} {exch_sql}
        )
        SELECT ticker, any_value(name) AS name, any_value(exchange) AS exchange,
               any_value(security_type) AS type, count(*) AS days,
               max(close) FILTER (WHERE rn = 1)       AS close,
               max(close)                             AS period_high,
               arg_max(trade_date, close)             AS high_day,
               min(close)                             AS period_low,
               arg_min(trade_date, close)             AS low_day,
               max(close) FILTER (WHERE rn = {n + 1}) AS close_before,
               max(trade_date)                        AS last_day
        FROM p
        GROUP BY ticker
        HAVING max(trade_date) = ? AND count(*) > {n}   -- priced on the last day
    """, [args.date_from, args.date_to, *type_params, *exch_params, args.date_to]).df()

    df["from_high_pct"] = (df.close / df.period_high - 1) * 100
    df["from_low_pct"] = (df.close / df.period_low - 1) * 100
    span = df.period_high - df.period_low
    df["range_pos_pct"] = ((df.close - df.period_low) / span.where(span > 0)) * 100
    df["trend_pct"] = (df.close / df.close_before - 1) * 100

    fallen = df.from_high_pct <= -args.min_drop
    rising = df.trend_pct > 0
    bounced = df.from_low_pct >= args.min_bounce
    df["signal"] = "diving"
    df.loc[fallen & rising & ~bounced, "signal"] = "bottoming"
    df.loc[fallen & rising & bounced, "signal"] = "recovering"
    df.loc[~fallen, "signal"] = "near_high"

    df = df[df.close > args.min_price]
    if args.signals:
        df = df[df.signal.isin(args.signals)]
    df = df.sort_values("from_high_pct").head(args.top).reset_index(drop=True)
    for c in ("from_high_pct", "from_low_pct", "range_pos_pct", "trend_pct"):
        df[c] = df[c].round(2)
    for c in ("close", "period_high", "period_low"):
        df[c] = df[c].round(4)
    df.insert(0, "rank", range(1, len(df) + 1))
    df.attrs["console"] = ["rank", "ticker", "name", "type", "close", "period_high",
                           "high_day", "period_low", "low_day", "from_high_pct",
                           "from_low_pct", "range_pos_pct", "trend_pct", "signal"]
    return df


def _reversal_detection_args(p):
    _base_args(p)
    _sort_strs_arg(p)
    p.add_argument("--decline-weeks", type=int, default=3, metavar="W",
                   help="W: number of consecutive weekly closes (5 trading days apart) "
                        "that fell before the bounce (default 3)")
    p.add_argument("--up-days", type=int, default=3, metavar="U",
                   help="U: number of consecutive rising days after the decline (default 3)")
    p.add_argument("--low-days", type=int, default=60, metavar="N",
                   help="N: window in trading days searched for the earlier low (default 60)")
    p.add_argument("--recent-days", type=int, default=10, metavar="R",
                   help="R: the last R trading days form the recent low, which must be "
                        "higher than the earlier low (default 10)")
    p.add_argument("--down-days", type=int, default=3, metavar="D",
                   help="D: falling days in a row that must end with a rising day (default 3)")
    p.add_argument("--volume-days", type=int, default=5, metavar="V",
                   help="V: price and average volume of the last V days are compared with "
                        "the V days before (default 5)")
    p.add_argument("--breakout-sma", type=int, default=20, metavar="N",
                   help="N: the close breaks above the N-day moving average (default 20)")
    p.add_argument("--cross-fast", type=int, default=20, metavar="F",
                   help="F: fast moving average that crosses above the slow one (default 20)")
    p.add_argument("--cross-slow", type=int, default=50, metavar="S",
                   help="S: slow moving average, must be greater than F (default 50)")
    p.add_argument("--lookback", type=int, default=5, metavar="L",
                   help="L: a breakout or cross counts when it happened within the last "
                        "L trading days (default 5)")
    p.add_argument("--min-signals", type=int, default=1, metavar="N",
                   help="only symbols that show at least N of the 6 signals (default 1)")
    p.add_argument("--min-price", type=float, default=0.0, metavar="USD",
                   help="the last close must be above this price (default 0)")


@analysis("reversal-detection",
          "Reversal detection with 6 signals: weekly decline then rising days, higher "
          "low after a new low, daily down-to-up turn, price up on rising volume, "
          "breakout above a moving average, fast average crossing above a slow one "
          "(split-adjusted, as of the last day of the range)",
          _reversal_detection_args)
def reversal_detection(con, args):
    W, U, N, R, D, V = (args.decline_weeks, args.up_days, args.low_days,
                        args.recent_days, args.down_days, args.volume_days)
    B, F, S, L = args.breakout_sma, args.cross_fast, args.cross_slow, args.lookback
    if min(W, U, R, D, V, B, F, S, L) < 1 or R >= N or F >= S:
        raise ValueError("Reversal detection needs every day count of at least 1, "
                         "--recent-days smaller than --low-days and --cross-fast "
                         "smaller than --cross-slow.")

    def sma(n):
        frame = (f"OVER (PARTITION BY ticker ORDER BY trade_date "
                 f"ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW)")
        return f"CASE WHEN count(close) {frame} = {n} THEN avg(close) {frame} END"

    weekly = ", ".join(
        f"max(close) FILTER (WHERE rn = {U + 1 + 5 * k}) AS w{k}" for k in range(W + 1))
    type_sql, type_params = in_clause("security_type", args.types)
    exch_sql, exch_params = in_clause("exchange", args.exchanges)
    df = con.execute(f"""
        WITH p AS (
            SELECT ticker, name, exchange, security_type, trade_date, close, low, volume,
                   prev, sma_b, sma_f, sma_s,
                   row_number() OVER (PARTITION BY ticker ORDER BY trade_date DESC) AS rn
            FROM (
                SELECT *, lag(close) OVER (PARTITION BY ticker ORDER BY trade_date) AS prev,
                       {sma(B)} AS sma_b, {sma(F)} AS sma_f, {sma(S)} AS sma_s
                FROM v_adjusted_prices
                WHERE trade_date BETWEEN ? AND ? AND close > 0 {type_sql} {exch_sql}
            )
        )
        SELECT ticker, any_value(name) AS name, any_value(exchange) AS exchange,
               any_value(security_type) AS type, count(*) AS history,
               max(close) FILTER (WHERE rn = 1) AS close,
               {weekly},
               CASE WHEN count(*) > {U} THEN
                    count(*) FILTER (WHERE rn <= {U} AND close > prev) END AS up_cnt,
               CASE WHEN count(*) >= {N} THEN
                    min(low) FILTER (WHERE rn BETWEEN {R + 1} AND {N}) END AS low_prev,
               CASE WHEN count(*) >= {N} THEN
                    min(low) FILTER (WHERE rn <= {R}) END AS low_recent,
               CASE WHEN count(*) > {D + 1} THEN
                    count(*) FILTER (WHERE rn BETWEEN 2 AND {D + 1} AND close < prev)
                    END AS down_cnt,
               count(*) FILTER (WHERE rn = 1 AND close > prev) AS up_now,
               CASE WHEN count(*) >= {2 * V} THEN
                    max(close) FILTER (WHERE rn = 1) /
                    max(close) FILTER (WHERE rn = {V + 1}) - 1 END AS ret_v,
               CASE WHEN count(*) >= {2 * V} THEN
                    avg(volume) FILTER (WHERE rn <= {V}) /
                    nullif(avg(volume) FILTER (WHERE rn BETWEEN {V + 1} AND {2 * V}), 0)
                    - 1 END AS vol_chg_pct,
               CASE WHEN count(*) > 5 THEN max(close) FILTER (WHERE rn = 1) /
                    max(close) FILTER (WHERE rn = 6) - 1 END AS ret_5d,
               max(sma_b) FILTER (WHERE rn = 1) AS sma_break,
               count(*) FILTER (WHERE rn BETWEEN 2 AND {L + 1} AND close <= sma_b)
                    AS was_below,
               max(sma_f) FILTER (WHERE rn = 1) AS sma_fast,
               max(sma_s) FILTER (WHERE rn = 1) AS sma_slow,
               count(*) FILTER (WHERE rn BETWEEN 2 AND {L + 1} AND sma_f <= sma_s)
                    AS was_under
        FROM p
        GROUP BY ticker
        HAVING max(trade_date) = ?            -- needs a price on the last day
    """, [args.date_from, args.date_to, *type_params, *exch_params, args.date_to]).df()

    for c in ("ret_v", "vol_chg_pct", "ret_5d"):
        df[c] = df[c] * 100
    df = df[df.close > args.min_price].reset_index(drop=True)

    def known(*cols):
        return df[list(cols)].notna().all(axis=1)

    def flag(cond, *cols):
        return cond.astype("boolean").mask(~known(*cols))

    wk = [f"w{k}" for k in range(W + 1)]
    declining = pd.Series(True, index=df.index)
    for k in range(W):                      # each earlier week closed higher than the next
        declining &= df[wk[k]] < df[wk[k + 1]]
    f = pd.DataFrame(index=df.index)
    f["decline_up"] = flag(declining & (df.up_cnt == U), *wk, "up_cnt")
    f["higher_low"] = flag((df.low_recent > df.low_prev) & (df.close > df.low_recent),
                           "low_prev", "low_recent")
    f["daily_turn"] = flag((df.up_now == 1) & (df.down_cnt == D), "down_cnt")
    f["volume_up"] = flag((df.ret_v > 0) & (df.vol_chg_pct > 0), "ret_v", "vol_chg_pct")
    f["breakout"] = flag((df.close > df.sma_break) & (df.was_below > 0), "sma_break")
    f["golden_cross"] = flag((df.sma_fast > df.sma_slow) & (df.was_under > 0),
                             "sma_fast", "sma_slow")

    unknown = [c for c in f.columns if f[c].isna().all()]
    if unknown:
        print(f"Not computable with {args.range_days} trading days of history "
              f"(shorten the windows, e.g. --decline-weeks 1 --low-days 15 "
              f"--recent-days 5 --breakout-sma 5 --cross-fast 5 --cross-slow 10): "
              f"{', '.join(unknown)}")

    df["fall_pct"] = (df[wk[0]] / df[wk[-1]] - 1) * 100       # across the weekly decline
    df["rise_pct"] = (df.close / df[wk[0]] - 1) * 100         # since the bottom
    df["passed"] = f.sum(axis=1).astype(int)
    df["computable"] = f.notna().sum(axis=1).astype(int)
    for c in f.columns:
        df["ok_" + c] = f[c].map({True: "Y", False: "N"}).fillna("-")
    df = df[df.passed >= max(args.min_signals, 0)]
    df = df.sort_values(["passed", "computable", "ret_5d"], ascending=False,
                        na_position="last")
    if not args.sort_strs:
        df = df.head(args.top)
    df.insert(0, "rank", range(1, len(df) + 1))
    df = strs.add_strs(con, df.reset_index(drop=True), args)
    if args.sort_strs:
        df = strs.sort_by_strs(df, args.top)
    df.attrs["console"] = ["rank", "ticker", "name", "type", "close", "strs", "confirm",
                           "strs_class", "passed", "computable", "ret_5d", "ret_21d", "rsi",
                           "vol_ratio", "fall_pct", "rise_pct", "low_prev", "low_recent",
                           "vol_chg_pct", "sma_break", "sma_fast", "sma_slow",
                           *["ok_" + c for c in f.columns]]
    return df


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------
def parse_date(text):
    return datetime.strptime(text, "%Y-%m-%d").date()


def apply_config(p, name):
    """Replace the built-in defaults of an analysis' options with config.json values
    (analyze.common first, then analyze.<name>). Options the file does not mention, and
    keys that do not belong to this analysis, are left alone."""
    cfg = {**app_config.section("analyze.common"), **app_config.section(f"analyze.{name}")}
    for a in p._actions:
        if a.dest not in cfg or a.dest == "help":
            continue
        value = cfg[a.dest]
        if value is not None:
            def conv(v):
                return a.type(v) if a.type and not isinstance(v, bool) else v
            try:
                value = [conv(v) for v in value] if isinstance(value, list) else conv(value)
            except (ValueError, TypeError, argparse.ArgumentTypeError) as e:
                raise SystemExit(f"{app_config.CONFIG_FILE}: analyze.{name}.{a.dest} = "
                                 f"{cfg[a.dest]!r} is not valid ({e})")
        a.default = value
        if a.help:                       # keep the help text in line with the new default
            a.help_orig = a.help         # (the web UI translates by the original text)
            a.help = app_config.with_default(a.help, value)


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True, metavar="ANALYSIS")
    sub.add_parser("list", help="list the available analyses")
    for name, (description, _, add_args) in ANALYSES.items():
        p = sub.add_parser(name, help=description, description=description)
        p.add_argument("--db", default=app_config.get("database.file", "nasdaq.duckdb"),
                       help="database file")
        p.add_argument("--from", dest="date_from", type=parse_date, metavar="DATE",
                       help="first day, YYYY-MM-DD (default: first day in the database)")
        p.add_argument("--to", dest="date_to", type=parse_date, metavar="DATE",
                       help="last day, YYYY-MM-DD (default: last day in the database)")
        p.add_argument("--csv", metavar="FILE", help="also save the result as CSV")
        if add_args:
            add_args(p)
        apply_config(p, name)
    return ap


def run_analysis(args, announce=None):
    """Open the database, validate the range, run the analysis.

    Returns (result DataFrame, info dict). Raises ValueError with a message
    for anything the user can fix. `announce(info)` is called before the run."""
    if not Path(args.db).is_file():
        raise ValueError(f"Database {args.db} not found. "
                         "Create it with load_csv_to_db.py.")
    con = duckdb.connect(args.db, read_only=True)
    try:
        first, last = con.execute(
            "SELECT min(trade_date), max(trade_date) FROM trading_days").fetchone()
        if first is None:
            raise ValueError("The database has no price data. Load CSV files first.")
        args.date_from = args.date_from or first
        args.date_to = args.date_to or last
        if args.date_from > args.date_to:
            raise ValueError("--from must not be after --to.")
        if getattr(args, "top", 1) < 1:
            raise ValueError("--top must be at least 1.")
        days = con.execute(
            "SELECT count(*) FROM trading_days WHERE trade_date BETWEEN ? AND ?",
            [args.date_from, args.date_to]).fetchone()[0]
        args.range_days = days
        info = {"command": args.command, "date_from": args.date_from,
                "date_to": args.date_to, "days": days, "first": first, "last": last}
        if announce:
            announce(info)
        if days == 0:
            raise ValueError("No trading days in that range.")
        return ANALYSES[args.command][1](con, args), info
    finally:
        con.close()


def ensure_selected_symbols_table(db):
    if not db or not Path(db).is_file():
        return
    con = duckdb.connect(db)
    try:
        con.execute("""
            CREATE TABLE IF NOT EXISTS selected_symbols (
                ticker   VARCHAR PRIMARY KEY,
                added_at TIMESTAMP NOT NULL DEFAULT now()
            )
        """)
    finally:
        con.close()


def main():
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pre.add_argument("--web", action="store_true")
    pre.add_argument("--port", type=int, default=app_config.get("web.port", 8081))
    pre.add_argument("--lan", action="store_true",
                     default=bool(app_config.get("web.lan", False)))
    pre.add_argument("--no-browser", action="store_true",
                     default=not app_config.get("web.open_browser", True))
    pre.add_argument("--db", default=app_config.get("database.file", "nasdaq.duckdb"))
    pre.add_argument("command", nargs="?")
    known, _ = pre.parse_known_args()
    ensure_selected_symbols_table(known.db)
    if known.web:
        import analyze_web
        analyze_web.serve(ANALYSES, build_parser, run_analysis, known.db,
                          known.port, known.command,
                          host="0.0.0.0" if known.lan else "127.0.0.1",
                          open_browser=not known.no_browser)
        return

    args = build_parser().parse_args()
    if args.command == "list":
        for name, (description, _, _) in ANALYSES.items():
            print(f"  {name:<18} {description}")
        return

    def announce(info):
        print(f"{info['command']}: {info['date_from']} to {info['date_to']} "
              f"({info['days']} trading days in the database; data available "
              f"{info['first']} to {info['last']})")

    try:
        result, _ = run_analysis(args, announce)
    except ValueError as e:
        sys.exit(str(e))
    if result.empty:
        print("No results.")
    else:
        with pd.option_context("display.width", 200, "display.max_columns", None,
                               "display.max_colwidth", 45,
                               "display.float_format", "{:,.2f}".format):
            shown = result[result.attrs.get("console", list(result.columns))]
            print(shown.to_string(index=False, formatters={
                c: "{:,.0f}".format for c in shown.columns
                if c in ("total_value_traded", "total_shares", "liquidity")}))
    if args.csv:
        result.to_csv(args.csv, index=False)
        print(f"Saved {len(result)} rows to {args.csv}")


if __name__ == "__main__":
    main()
