"""
Download end-of-day values for US-listed stocks and ETFs (Nasdaq plus NYSE,
NYSE American, NYSE Arca, Cboe) and save them as stock-YYYY-MM-DD.csv
(date = the trading day of the data).

Resumable: every record is appended to the CSV as soon as it is downloaded.
If the script hangs or is killed, run the same command again - tickers already
in stock-YYYY-MM-DD.csv are skipped and new records are appended to the file.
Without --date, the day used is the most recent weekday before today.
--from/--to download every weekday of a range, one file per day; days with no
data (market holidays) leave no file behind.

Data source: Nasdaq's own historical-quote API (api.nasdaq.com), the same one
behind the "Historical Data" tab on nasdaq.com. It is unofficial/undocumented,
so it may change or rate-limit you. Yahoo Finance is available as a fallback.

Fallback: with --source nasdaq (default), every symbol the Nasdaq API does not
return - and all of them if the API is blocked or timing out - is fetched
automatically from Yahoo Finance at the end of the same run.

Install:  pip install requests pandas yfinance

Usage:
  python nasdaq_daily.py                       # last trading day, all listed symbols
  python nasdaq_daily.py --list nasdaq         # only Nasdaq-listed (skip NYSE etc.)
  python nasdaq_daily.py --rate 1              # slower: 1 request per second
  python nasdaq_daily.py --date 2026-12-10     # a specific past day
  python nasdaq_daily.py --from 2026-12-03 --to 2026-12-09   # every weekday in the range
  python nasdaq_daily.py --from 2026-12-03     # from that day to the last trading day
  python nasdaq_daily.py AAPL MSFT NVDA        # only these tickers
  python nasdaq_daily.py --source yahoo        # use Yahoo instead of Nasdaq
  python nasdaq_daily.py --refill --source yahoo   # fill gaps in ALL existing day files
  python nasdaq_daily.py --date 2026-12-10 --retry-nodata --source yahoo

Throttle (--rate): maximum requests per second across all workers.
Default is 2. Nasdaq publishes no official limit for this API, so keep it low
for full runs (about 4,500 tickers = ~38 min at 2/s, ~75 min at 1/s).
"""
import argparse
import csv
import glob
import io
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta

import pandas as pd
import requests

import app_config

# Every value below can be changed in config.json ("download" section).
_cfg = app_config.get
SYMBOL_LIST_URL = _cfg("download.urls.nasdaq_listed",
                       "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt")
OTHER_LIST_URL = _cfg("download.urls.other_listed",
                      "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt")
HISTORY_URL = _cfg("download.urls.history",
                   "https://api.nasdaq.com/api/quote/{symbol}/historical")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.nasdaq.com",
    "Referer": "https://www.nasdaq.com/",
}
DEFAULT_RATE = float(_cfg("download.rate", 2.0))   # requests per second
WORKERS = int(_cfg("download.workers", 4))         # threads; the rate limiter controls the pace
RETRIES = int(_cfg("download.retries", 2))
REQUEST_TIMEOUT = float(_cfg("download.request_timeout_seconds", 10))
LIST_TIMEOUT = float(_cfg("download.symbol_list_timeout_seconds", 30))
REACHABLE_TIMEOUT = float(_cfg("download.reachability_timeout_seconds", 8))


# --------------------------------------------------------------------------
# Throttle
# --------------------------------------------------------------------------
class RateLimiter:
    """Thread-safe limiter: at most `rate` requests per second in total."""

    def __init__(self, rate):
        self.interval = 1.0 / rate
        self.lock = threading.Lock()
        self.next_slot = time.monotonic()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            slot = max(self.next_slot, now)
            self.next_slot = slot + self.interval
        delay = slot - now
        if delay > 0:
            time.sleep(delay)

    def penalize(self, seconds):
        """Pause every thread for `seconds` (used after a 429 response)."""
        with self.lock:
            self.next_slot = max(self.next_slot, time.monotonic() + seconds)


# --------------------------------------------------------------------------
# Ticker list
# --------------------------------------------------------------------------
def get_nasdaq_symbols():
    """Return {symbol: asset_class} for all Nasdaq-listed securities."""
    r = requests.get(SYMBOL_LIST_URL, timeout=LIST_TIMEOUT)
    r.raise_for_status()
    # keep_default_na=False: a ticker named "NA" must not be read as NaN
    df = pd.read_csv(io.StringIO(r.text), sep="|", keep_default_na=False)
    df = df[~df["Symbol"].astype(str).str.startswith("File Creation")]
    df = df[df["Test Issue"] == "N"]
    df = df[~df["Symbol"].astype(str).str.contains(r"\$")]
    return {
        row.Symbol: ("etf" if row.ETF == "Y" else "stocks")
        for row in df.itertuples()
    }


def get_other_symbols():
    """Return {symbol: asset_class} for securities listed on NYSE, NYSE American,
    NYSE Arca, Cboe and IEX (Nasdaq's otherlisted.txt)."""
    r = requests.get(OTHER_LIST_URL, timeout=LIST_TIMEOUT)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), sep="|", keep_default_na=False)
    df = df[~df["ACT Symbol"].astype(str).str.startswith("File Creation")]
    df = df[df["Test Issue"] == "N"]
    df = df[~df["ACT Symbol"].astype(str).str.contains(r"\$")]   # preferreds
    return {
        row[1]: ("etf" if row.ETF == "Y" else "stocks")   # row[1] = ACT Symbol
        for row in df.itertuples()
    }


# --------------------------------------------------------------------------
# Nasdaq source
# --------------------------------------------------------------------------
def _num(text):
    """'$1,234.50' -> 1234.5 ; 'N/A' -> None."""
    if text is None:
        return None
    text = str(text).replace("$", "").replace(",", "").strip()
    try:
        return float(text)
    except ValueError:
        return None


def _retry_after(response, attempt):
    """Seconds to wait after a 429: the Retry-After header, else backoff."""
    header = response.headers.get("Retry-After", "")
    if header.isdigit():
        return int(header)
    return 5 * (attempt + 1)


NASDAQ_ERROR = object()   # returned when every retry failed (blocked/timeouts)
MAX_CONSECUTIVE_ERRORS = int(_cfg("download.max_consecutive_errors", 6))


def nasdaq_api_reachable(timeout=REACHABLE_TIMEOUT):
    """Quick check (one request, no retries) so a blocked API is detected in
    seconds instead of after minutes of per-ticker timeouts."""
    try:
        r = requests.get(
            HISTORY_URL.format(symbol="AAPL"), headers=HEADERS, timeout=timeout,
            params={"assetclass": "stocks", "limit": 1,
                    "fromdate": (date.today() - timedelta(days=10)).isoformat(),
                    "todate": date.today().isoformat()})
        return r.status_code < 500 and r.status_code != 429
    except requests.RequestException:
        return False


def nasdaq_fetch_one(session, limiter, symbol, asset_class, from_date, to_date):
    """Return the most recent row (dict) in the date range, None when the API
    has no data for it, or NASDAQ_ERROR when all retries failed."""
    params = {
        "assetclass": asset_class,
        "fromdate": from_date.isoformat(),
        "todate": to_date.isoformat(),
        "limit": 10,
    }
    for attempt in range(RETRIES):
        limiter.wait()
        try:
            r = session.get(
                HISTORY_URL.format(symbol=symbol),
                params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT,
            )
            if r.status_code == 429:           # rate-limited: pause everyone
                limiter.penalize(_retry_after(r, attempt))
                continue
            r.raise_for_status()
            payload = r.json().get("data") or {}
            rows = (payload.get("tradesTable") or {}).get("rows") or []
            if not rows:
                return None
            row = rows[0]                      # newest first
            return {
                "Date": datetime.strptime(row["date"], "%m/%d/%Y").date(),
                "Ticker": symbol,
                "Open": _num(row.get("open")),
                "High": _num(row.get("high")),
                "Low": _num(row.get("low")),
                "Close": _num(row.get("close")),
                "Volume": _num(row.get("volume")),
            }
        except (requests.RequestException, ValueError, KeyError):
            limiter.penalize(1 + attempt)
    return NASDAQ_ERROR


def fetch_nasdaq(symbols, target_date, rate, save):
    limiter = RateLimiter(rate)
    eta_min = len(symbols) / rate / 60
    print(f"Throttle: {rate:g} requests/second (estimated {eta_min:.0f} min)")

    done = 0
    errors = 0   # consecutive failures
    with requests.Session() as session, ThreadPoolExecutor(WORKERS) as pool:
        futures = [
            pool.submit(nasdaq_fetch_one, session, limiter,
                        sym, cls, target_date, target_date)
            for sym, cls in symbols.items()
        ]
        try:
            for f in as_completed(futures):
                done += 1
                if done % 250 == 0 or done == len(futures):
                    print(f"  {done}/{len(futures)} tickers processed")
                row = f.result()
                if row is NASDAQ_ERROR:
                    errors += 1
                    if errors >= MAX_CONSECUTIVE_ERRORS:
                        print(f"  Nasdaq API not responding ({errors} failures "
                              f"in a row); giving up on it.")
                        pool.shutdown(wait=False, cancel_futures=True)
                        return
                    continue
                errors = 0
                if row:
                    save([row])
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise


# --------------------------------------------------------------------------
# Yahoo fallback (batched; --rate does not apply)
# --------------------------------------------------------------------------
# yfinance silently returns nothing for tickers in a batch when Yahoo throttles
# it, which looks exactly like "no data". So tickers without data are retried
# in smaller batches, and only recorded as "no data" once a retry round finds
# nothing new. Batch size per round:
YAHOO_ROUNDS = tuple(int(n) for n in _cfg("download.yahoo_batch_sizes", [200, 50, 20, 20]))
YAHOO_BATCH_PAUSE = float(_cfg("download.yahoo_batch_pause_seconds", 1))
YAHOO_ROUND_PAUSE = float(_cfg("download.yahoo_round_pause_seconds", 5))


def _yahoo_batch(yf, batch, target_date):
    """Download one batch; return {ticker: row} for tickers with data on the day."""
    try:
        data = yf.download(batch, start=target_date.isoformat(),
                           end=(target_date + timedelta(days=1)).isoformat(),
                           auto_adjust=False, group_by="ticker",
                           progress=False, threads=True)
    except Exception:
        return {}
    rows = {}
    if data.empty:
        return rows
    for t in batch:
        try:
            df = data[t] if data.columns.nlevels > 1 else data
            df = df.dropna(subset=["Close"])
            if df.empty or df.index[-1].date() != target_date:
                continue
            last = df.iloc[-1]
            rows[t] = {
                "Date": target_date, "Ticker": t,
                "Open": last["Open"], "High": last["High"],
                "Low": last["Low"], "Close": last["Close"],
                "Volume": last["Volume"],
            }
        except KeyError:
            continue
    return rows


def fetch_yahoo(symbols, target_date, rate, save):
    import logging
    import yfinance as yf

    # yfinance logs one error per ticker without data (mostly warrants/rights,
    # which Yahoo does not carry); they are summarised below instead.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)

    pending = [s.replace(".", "-") for s in symbols]
    confirmed = False
    for rnd, size in enumerate(YAHOO_ROUNDS, 1):
        if not pending:
            confirmed = True
            break
        print(f"  Yahoo round {rnd}: {len(pending)} tickers, batches of {size}")
        still, found = [], 0
        for n, i in enumerate(range(0, len(pending), size), 1):
            batch = pending[i:i + size]
            rows = _yahoo_batch(yf, batch, target_date)
            save(list(rows.values()))
            found += len(rows)
            still += [t for t in batch if t not in rows]
            if n % 10 == 0:
                print(f"    {min(i + size, len(pending))}/{len(pending)}")
            time.sleep(YAHOO_BATCH_PAUSE)   # small pause between batches
        pending = still
        print(f"    found {found}, still without data: {len(pending)}")
        if rnd >= 2 and found == 0:     # a retry round found nothing new
            confirmed = True
            break
        time.sleep(YAHOO_ROUND_PAUSE)
    if confirmed:
        save.mark_no_data(pending)
    else:
        print(f"  {len(pending)} tickers unresolved (Yahoo kept returning new "
              f"data on retries - probably throttling); NOT recorded as 'no "
              f"data'. Rerun the same command to retry them.")


# --------------------------------------------------------------------------
# Resumable CSV output
# --------------------------------------------------------------------------
COLUMNS = ["Date", "Ticker", "Open", "High", "Low", "Close", "Volume"]


class CsvSink:
    """Appends rows to the day's CSV and remembers which tickers are done."""

    def __init__(self, filename, target_date, retry_nodata=False):
        self.filename = filename
        self.target_date = target_date
        self.done = set()
        self.saved = 0
        # tickers Yahoo has confirmed it has no data for on this day (skipped
        # on reruns unless retry_nodata, which also clears the list)
        self.nodata_file = f"{os.path.splitext(filename)[0]}.yahoo-nodata.txt"
        self.nodata = set()
        if retry_nodata and os.path.exists(self.nodata_file):
            os.remove(self.nodata_file)
        if os.path.exists(self.nodata_file):
            with open(self.nodata_file, encoding="utf-8") as f:
                self.nodata = {line.strip() for line in f if line.strip()}
        needs_newline = False
        if os.path.exists(filename) and os.path.getsize(filename) > 0:
            with open(filename, newline="", encoding="utf-8") as f:
                for rec in csv.DictReader(f):
                    if rec.get("Ticker"):
                        self.done.add(rec["Ticker"])
            with open(filename, "rb") as f:   # killed mid-line? start a new one
                f.seek(-1, os.SEEK_END)
                needs_newline = f.read(1) not in (b"\n", b"\r")
        else:
            with open(filename, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(COLUMNS)
        if needs_newline:
            with open(filename, "a", encoding="utf-8") as f:
                f.write("\n")

    def remaining(self, symbols, skip_nodata=True):
        """Drop tickers already saved (and, with skip_nodata, tickers Yahoo is
        known to lack). Yahoo stores '.' as '-'."""
        skip = self.done | self.nodata if skip_nodata else self.done
        return {s: c for s, c in symbols.items()
                if s not in skip and s.replace(".", "-") not in skip}

    def mark_no_data(self, tickers):
        new = [t for t in tickers if t not in self.nodata and t not in self.done]
        if not new:
            return
        with open(self.nodata_file, "a", encoding="utf-8") as f:
            f.writelines(t + "\n" for t in new)
        self.nodata.update(new)

    def __call__(self, rows):
        rows = [r for r in rows
                if r["Date"] == self.target_date and r["Ticker"] not in self.done]
        if not rows:
            return
        with open(self.filename, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for r in rows:
                w.writerow([r[c] for c in COLUMNS])
                self.done.add(r["Ticker"])
            f.flush()
        self.saved += len(rows)


def default_trading_day():
    """Most recent weekday before today."""
    d = date.today() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def parse_date(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date (use YYYY-MM-DD)")


def positive_float(text):
    value = float(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("tickers", nargs="*", help="optional tickers (default: all listed)")
    ap.add_argument("--list", choices=["all", "nasdaq", "other"],
                    default=_cfg("download.list", "all"),
                    dest="symbol_list",
                    help="symbol lists to download: nasdaq = Nasdaq-listed, other = "
                         "NYSE/NYSE American/Arca/Cboe, all = both (default)")
    ap.add_argument("--date", type=parse_date,
                    help="specific trading day, YYYY-MM-DD (default: last trading day)")
    ap.add_argument("--from", dest="date_from", metavar="DATE", type=parse_date,
                    help="first day of a range, YYYY-MM-DD (use with --to, or alone "
                         "to run up to the last trading day); weekends are skipped. "
                         "With --refill: only existing files in the range")
    ap.add_argument("--to", dest="date_to", metavar="DATE", type=parse_date,
                    help="last day of the range, YYYY-MM-DD (needs --from)")
    ap.add_argument("--retry-nodata", action="store_true",
                    help="forget the saved 'no data' list for the day and ask Yahoo "
                         "for those tickers again (older lists may be wrong: Yahoo "
                         "sometimes returns nothing while throttling)")
    ap.add_argument("--refill", action="store_true",
                    help="process every existing stock-*.csv day (implies "
                         "--retry-nodata): fills in tickers that are missing")
    ap.add_argument("--source", choices=["nasdaq", "yahoo"],
                    default=_cfg("download.source", "nasdaq"))
    ap.add_argument("--rate", type=positive_float, default=DEFAULT_RATE,
                    help=f"max requests per second for the Nasdaq source "
                         f"(default {DEFAULT_RATE:g}; e.g. 0.5 = one every 2 s)")
    args = ap.parse_args()

    if args.date and (args.date_from or args.date_to):
        ap.error("--date cannot be combined with --from/--to.")
    if args.date_to and not args.date_from:
        ap.error("--to needs --from.")
    if args.date_from and (args.date_to or default_trading_day()) < args.date_from:
        ap.error("--from must not be after --to (or after the last trading day).")
    if args.date_from and args.date_to and args.date_from > args.date_to:
        ap.error("--from must not be after --to.")

    if args.rate > 5 and args.source == "nasdaq":
        print("Warning: rates above ~5 requests/second risk being blocked.")

    if args.tickers:
        symbols = {t.upper(): "stocks" for t in args.tickers}
    else:
        print(f"Fetching symbol lists ({args.symbol_list})...")
        symbols = {}
        if args.symbol_list in ("all", "nasdaq"):
            symbols.update(get_nasdaq_symbols())
        if args.symbol_list in ("all", "other"):
            for sym, cls in get_other_symbols().items():
                symbols.setdefault(sym, cls)
    print(f"{len(symbols)} tickers; source = {args.source}")

    if args.refill:
        days = sorted(datetime.strptime(m.group(1), "%Y-%m-%d").date()
                      for f in glob.glob("stock-*.csv")
                      if (m := re.fullmatch(r"stock-(\d{4}-\d{2}-\d{2})\.csv", f)))
        if args.date_from:
            end = args.date_to or date.max
            days = [d for d in days if args.date_from <= d <= end]
        elif args.date:
            days = [d for d in days if d == args.date]
        if not days:
            sys.exit("--refill: no matching stock-YYYY-MM-DD.csv files found.")
        print(f"--refill: {len(days)} days: {days[0]} .. {days[-1]}")
    elif args.date_from:
        end = args.date_to or default_trading_day()
        days = [args.date_from + timedelta(n)
                for n in range((end - args.date_from).days + 1)]
        days = [d for d in days if d.weekday() < 5 and d <= date.today()]
        if not days:
            sys.exit(f"No weekdays between {args.date_from} and {end}.")
        print(f"Range {args.date_from} .. {end}: {len(days)} weekdays")
    else:
        days = [args.date or default_trading_day()]

    for target_date in days:
        run_day(args, symbols, target_date)


def run_day(args, symbols, target_date):
    if target_date.weekday() >= 5:
        sys.exit(f"{target_date} is a {target_date:%A}: the market is closed, so "
                 f"there is no data. Use a weekday (e.g. "
                 f"{target_date - timedelta(days=target_date.weekday() - 4)}).")
    filename = f"stock-{target_date:%Y-%m-%d}.csv"
    print(f"=== {target_date} ===")
    sink = CsvSink(filename, target_date,
                   retry_nodata=args.retry_nodata or args.refill)
    if sink.done:
        print(f"Resuming {filename}: {len(sink.done)} tickers already saved")
    todo = sink.remaining(symbols, skip_nodata=(args.source == "yahoo"))
    print(f"{len(todo)} tickers to download for {target_date}")

    try:
        if args.source == "nasdaq":
            if nasdaq_api_reachable():
                fetch_nasdaq(todo, target_date, args.rate, sink)
            else:
                print("Nasdaq API not reachable (timeout/blocked); "
                      "using Yahoo only.")
            # Anything the Nasdaq API did not return is fetched from Yahoo
            missing = sink.remaining(symbols)
            if missing:
                print(f"{len(missing)} symbols still missing; "
                      f"fetching them from Yahoo...")
                fetch_yahoo(missing, target_date, args.rate, sink)
        else:
            fetch_yahoo(todo, target_date, args.rate, sink)
    except KeyboardInterrupt:
        sys.exit(f"\nInterrupted. {sink.saved} new rows saved to {filename}; "
                 f"rerun the same command to continue.")

    print(f"Added {sink.saved} new rows to {filename} "
          f"({len(sink.done)} tickers in file)")
    if sink.nodata:
        print(f"{len(sink.nodata)} tickers have no data from Yahoo for "
              f"{target_date} (mostly warrants/rights); listed in "
              f"{sink.nodata_file}")
    if not sink.done:
        print("No data returned (market closed that day, or the source is "
              "blocking requests).")
        for leftover in (filename, sink.nodata_file):   # do not leave empty files
            if os.path.exists(leftover) and (leftover == sink.nodata_file or
                                             os.path.getsize(leftover) < 200):
                os.remove(leftover)


if __name__ == "__main__":
    main()
