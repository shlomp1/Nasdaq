"""
Load the daily stock-YYYY-MM-DD.csv files (made by Nasdaq_Daily.py) into a
DuckDB database, creating the schema on first run.

Schema (parent -> child):

  exchanges ------------+
                        +--> securities --+
  security_types -------+                 |
                                          +--> daily_prices
  trading_days --+------------------------+         ^
                 +--> import_files -------------------+

  exchanges       exchange_code PK            where a security is listed
  security_types  security_type PK            stock / etf / warrant / right / unit / unknown
  securities      security_id PK, ticker UNIQUE, FK exchange_code, FK security_type
  trading_days    trade_date PK               one row per loaded day
  import_files    file_id PK, filename UNIQUE, FK trade_date    audit of loaded CSVs
  daily_prices    PK (security_id, trade_date), FK security_id, FK trade_date,
                  FK file_id                  the OHLCV facts
  splits          PK (security_id, trade_date), FK security_id   stock splits:
                  factor = new shares per old share (2 = 2-for-1, 0.02 = 1-for-50),
                  source 'detected' (found by this script) or 'manual',
                  status 'active' or 'rejected'
  v_daily_prices  view joining the tables above; prices exactly as traded
  v_adjusted_prices  same, but open/high/low/close/volume adjusted for every
                  ACTIVE split after the day (so prices are comparable over time)

Without file arguments every stock-*.csv is scanned and files that are already
loaded are SKIPPED. When a file is named on the command line it is SYNCED with
the database: only the rows of that day are touched - rows no longer in the CSV
are deleted, rows with changed values are updated, new rows are added, and
unchanged rows are left alone.

Security names/exchanges come from Nasdaq's symbol lists; tickers not found
there (or when offline) are stored with NULL name/exchange.

Splits: stored prices are as traded, so a split looks like a price jump. After
loading, days where the price moved by a common split ratio while the dollar
volume stayed about equal are recorded in `splits` (source 'detected'). Correct
a wrong guess with --reject-split, or record a split the detection missed with
--add-split. Detection never overrides your manual entries or rejections.

Install:  pip install duckdb pandas requests

Usage:
  python load_csv_to_db.py                          # load new stock-*.csv, skip loaded
  python load_csv_to_db.py stock-2026-12-10.csv     # add or sync this file
  python load_csv_to_db.py "stock-*.csv"            # sync all matching files
  python load_csv_to_db.py --reload stock-2026-12-10.csv   # wipe that day, load it again
  python load_csv_to_db.py a.csv b.csv --db other.duckdb
  python load_csv_to_db.py --no-listings            # do not download symbol lists
  python load_csv_to_db.py --add-split DPU 2026-12-17 1:50   # 1-for-50 reverse split
  python load_csv_to_db.py --add-split AAPL 2026-06-09 4:1   # 4-for-1 split
  python load_csv_to_db.py --reject-split FOFO 2026-12-15    # not a real split
(DATE is the first day trading at the post-split price. NEW:OLD = shares after
per shares before.)
"""
import argparse
import glob
import io
import re
import sys
from datetime import date, datetime
from pathlib import Path

import duckdb
import pandas as pd
import requests

import app_config

# Defaults come from config.json ("database", "download" and "loader" sections).
NASDAQ_LIST_URL = app_config.get("download.urls.nasdaq_listed",
                                 "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt")
OTHER_LIST_URL = app_config.get("download.urls.other_listed",
                                "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt")
LIST_TIMEOUT = float(app_config.get("download.symbol_list_timeout_seconds", 30))

EXCHANGES = [
    ("Q", "Nasdaq"),
    ("N", "NYSE"),
    ("A", "NYSE American"),
    ("P", "NYSE Arca"),
    ("Z", "Cboe BZX"),
    ("V", "IEX"),
    ("F", "Other (code F in Nasdaq's list)"),
    ("M", "Other (code M in Nasdaq's list)"),
]
SECURITY_TYPES = [
    ("stock", "Common stock, ADR, units of shares and similar"),
    ("etf", "Exchange-traded fund"),
    ("warrant", "Warrant"),
    ("right", "Subscription right"),
    ("unit", "SPAC unit (shares plus warrants/rights)"),
    ("unknown", "Not found in the symbol lists"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS exchanges (
    exchange_code VARCHAR PRIMARY KEY,
    name          VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS security_types (
    security_type VARCHAR PRIMARY KEY,
    description   VARCHAR NOT NULL
);
CREATE SEQUENCE IF NOT EXISTS seq_security_id START 1;
CREATE TABLE IF NOT EXISTS securities (
    security_id   INTEGER PRIMARY KEY DEFAULT nextval('seq_security_id'),
    ticker        VARCHAR NOT NULL UNIQUE,      -- as in the CSV ('.' written as '-')
    listed_symbol VARCHAR,                      -- symbol as in Nasdaq's list
    name          VARCHAR,
    exchange_code VARCHAR REFERENCES exchanges (exchange_code),
    security_type VARCHAR NOT NULL REFERENCES security_types (security_type)
);
CREATE TABLE IF NOT EXISTS trading_days (
    trade_date DATE PRIMARY KEY
);
CREATE SEQUENCE IF NOT EXISTS seq_file_id START 1;
CREATE TABLE IF NOT EXISTS import_files (
    file_id    INTEGER PRIMARY KEY DEFAULT nextval('seq_file_id'),
    filename   VARCHAR NOT NULL UNIQUE,
    trade_date DATE NOT NULL REFERENCES trading_days (trade_date),
    row_count  INTEGER NOT NULL,
    loaded_at  TIMESTAMP NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS daily_prices (
    security_id INTEGER NOT NULL REFERENCES securities (security_id),
    trade_date  DATE    NOT NULL REFERENCES trading_days (trade_date),
    open        DOUBLE,
    high        DOUBLE,
    low         DOUBLE,
    close       DOUBLE  NOT NULL,
    volume      BIGINT,
    file_id     INTEGER NOT NULL REFERENCES import_files (file_id),
    PRIMARY KEY (security_id, trade_date)
);
-- Prices are stored as traded (not split-adjusted). A split is recorded as the
-- first day at the new price. Detection finds days where the price moved by a
-- common split ratio while volume moved the opposite way, so that dollar volume
-- (price x volume) stayed about equal.
CREATE TABLE IF NOT EXISTS splits (
    security_id  INTEGER NOT NULL REFERENCES securities (security_id),
    trade_date   DATE    NOT NULL,     -- first day trading at the post-split price
    factor       DOUBLE  NOT NULL CHECK (factor > 0 AND factor <> 1),
                                       -- new shares per old share: 2 = 2-for-1,
                                       -- 0.02 = 1-for-50 (reverse)
    source       VARCHAR NOT NULL CHECK (source IN ('detected', 'manual')),
    status       VARCHAR NOT NULL DEFAULT 'active'
                         CHECK (status IN ('active', 'rejected')),
    prev_close   DOUBLE,               -- evidence (detected splits only)
    close        DOUBLE,
    price_ratio  DOUBLE,
    volume_ratio DOUBLE,
    PRIMARY KEY (security_id, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_splits_date     ON splits (trade_date);
CREATE INDEX IF NOT EXISTS idx_prices_date     ON daily_prices (trade_date);
CREATE INDEX IF NOT EXISTS idx_prices_file     ON daily_prices (file_id);
CREATE INDEX IF NOT EXISTS idx_sec_exchange    ON securities (exchange_code);
CREATE INDEX IF NOT EXISTS idx_sec_type        ON securities (security_type);
CREATE INDEX IF NOT EXISTS idx_files_date      ON import_files (trade_date);

CREATE OR REPLACE VIEW v_daily_prices AS
SELECT p.trade_date, s.ticker, s.name, e.name AS exchange, s.security_type,
       p.open, p.high, p.low, p.close, p.volume, f.filename, p.security_id
FROM daily_prices p
JOIN securities s     ON s.security_id = p.security_id
LEFT JOIN exchanges e ON e.exchange_code = s.exchange_code
JOIN import_files f   ON f.file_id = p.file_id;

-- Prices adjusted for splits: every ACTIVE split after a day divides the price
-- (and multiplies the volume) of that day by its factor.
CREATE OR REPLACE VIEW v_adjusted_prices AS
SELECT trade_date, ticker, name, exchange, security_type,
       open / cum AS open, high / cum AS high, low / cum AS low,
       close / cum AS close,
       volume * cum AS volume,
       close AS raw_close, volume AS raw_volume, cum AS split_factor,
       filename, security_id
FROM (
    SELECT d.*, COALESCE((SELECT product(sp.factor) FROM splits sp
                          WHERE sp.security_id = d.security_id
                            AND sp.status = 'active'
                            AND sp.trade_date > d.trade_date), 1.0) AS cum
    FROM v_daily_prices d
);
"""


def init_db(con):
    # replaced by the `splits` table (older databases only)
    con.execute("DROP TABLE IF EXISTS suspected_splits")
    con.execute(SCHEMA)
    con.executemany(
        "INSERT INTO exchanges SELECT ?, ? "
        "WHERE NOT EXISTS (SELECT 1 FROM exchanges WHERE exchange_code = ?)",
        [(c, n, c) for c, n in EXCHANGES])
    con.executemany(
        "INSERT INTO security_types SELECT ?, ? "
        "WHERE NOT EXISTS (SELECT 1 FROM security_types WHERE security_type = ?)",
        [(t, d, t) for t, d in SECURITY_TYPES])


# --------------------------------------------------------------------------
# Symbol lists (name / exchange / type)
# --------------------------------------------------------------------------
def classify(name, is_etf):
    if is_etf:
        return "etf"
    if re.search(r"\bWarrants?\b", name, re.I):
        return "warrant"
    if re.search(r"\bRights?\b", name, re.I):
        return "right"
    if re.search(r"\bUnits?\b", name, re.I):
        return "unit"
    return "stock"


def _read_list(url):
    r = requests.get(url, timeout=LIST_TIMEOUT)
    r.raise_for_status()
    # keep_default_na=False: a ticker named "NA" must not become NaN
    return pd.read_csv(io.StringIO(r.text), sep="|", keep_default_na=False)


def fetch_listings():
    """DataFrame: ticker, listed_symbol, name, exchange_code, security_type."""
    rows = []
    df = _read_list(NASDAQ_LIST_URL)
    df = df[~df["Symbol"].astype(str).str.startswith("File Creation")]
    for r in df.itertuples():
        rows.append((r.Symbol, r.Symbol, r[2], "Q", classify(r[2], r.ETF == "Y")))
    df = _read_list(OTHER_LIST_URL)
    df = df[~df["ACT Symbol"].astype(str).str.startswith("File Creation")]
    for r in df.itertuples():
        sym = r[1]
        rows.append((sym, sym, r[2], r.Exchange or None, classify(r[2], r.ETF == "Y")))
    out = pd.DataFrame(rows, columns=["listed_symbol", "x", "name",
                                      "exchange_code", "security_type"])
    out["ticker"] = out["listed_symbol"].str.replace(".", "-", regex=False)
    out["name"] = out["name"].str.strip()
    # Nasdaq-listed first, so it wins if a symbol were in both lists
    out = out.drop_duplicates("ticker")
    return out[["ticker", "listed_symbol", "name", "exchange_code", "security_type"]]


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------
def file_date(path):
    m = re.search(r"(\d{4}-\d{2}-\d{2})", Path(path).name)
    if not m:
        raise ValueError("file name must contain YYYY-MM-DD")
    return datetime.strptime(m.group(1), "%Y-%m-%d").date()


def sql_str(text):
    return "'" + str(text).replace("'", "''") + "'"


def load_file(con, path, trade_date, sync, reload=False):
    """Load a CSV. If it is already loaded: skip it, or - when sync is True -
    apply only the differences (delete / update / add) for that day. When
    reload is True, everything stored for that day is removed first and the
    file is loaded from scratch."""
    name = Path(path).name
    existing = con.execute(
        "SELECT file_id FROM import_files WHERE filename = ?", [name]).fetchone()
    if existing and not sync and not reload:
        return "skipped (already loaded)"

    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE src AS
        SELECT Date AS trade_date, Ticker AS ticker,
               ROUND(Open, 4) AS open, ROUND(High, 4) AS high,
               ROUND(Low, 4) AS low, ROUND(Close, 4) AS close,
               CAST(Volume AS BIGINT) AS volume
        FROM read_csv({sql_str(path)}, header = true, columns = {{
            'Date': 'DATE', 'Ticker': 'VARCHAR', 'Open': 'DOUBLE',
            'High': 'DOUBLE', 'Low': 'DOUBLE', 'Close': 'DOUBLE',
            'Volume': 'DOUBLE'}})
        WHERE Close IS NOT NULL AND Ticker IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY Ticker) = 1
    """)
    rows, bad = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE trade_date <> ?) FROM src",
        [trade_date]).fetchone()
    if bad:
        return f"FAILED: {bad} rows have a Date different from the file name"
    if rows == 0:
        return "skipped (no rows)"

    if reload:
        # separate autocommitted statements: DuckDB cannot delete child and
        # parent rows in one transaction (foreign key limitation)
        con.execute("DELETE FROM daily_prices WHERE trade_date = ?", [trade_date])
        con.execute("DELETE FROM import_files WHERE trade_date = ?", [trade_date])
        existing = None

    con.begin()
    try:
        con.execute("INSERT INTO trading_days SELECT ? WHERE NOT EXISTS "
                    "(SELECT 1 FROM trading_days WHERE trade_date = ?)",
                    [trade_date, trade_date])
        con.execute("""
            INSERT INTO securities (ticker, listed_symbol, name, exchange_code,
                                    security_type)
            SELECT t.ticker, l.listed_symbol, l.name, l.exchange_code,
                   COALESCE(l.security_type, 'unknown')
            FROM (SELECT ticker FROM src) t
            LEFT JOIN listings l ON l.ticker = t.ticker
            WHERE t.ticker NOT IN (SELECT ticker FROM securities)
        """)
        if not existing:
            file_id = con.execute(
                "INSERT INTO import_files (filename, trade_date, row_count) "
                "VALUES (?, ?, ?) RETURNING file_id", [name, trade_date, rows]
            ).fetchone()[0]
            con.execute("""
                INSERT INTO daily_prices
                SELECT s.security_id, src.trade_date, src.open, src.high,
                       src.low, src.close, src.volume, ?
                FROM src JOIN securities s ON s.ticker = src.ticker
            """, [file_id])
            con.commit()
            return f"reloaded {rows} rows" if reload else f"loaded {rows} rows"

        # ---- sync an already-loaded file: only the differences ------------
        file_id = existing[0]
        con.execute("""
            CREATE OR REPLACE TEMP TABLE cur AS
            SELECT s.security_id, src.open, src.high, src.low, src.close,
                   src.volume
            FROM src JOIN securities s ON s.ticker = src.ticker
        """)
        n_del = con.execute("""
            SELECT count(*) FROM daily_prices p
            WHERE p.file_id = ? AND p.security_id NOT IN
                  (SELECT security_id FROM cur)""", [file_id]).fetchone()[0]
        n_upd = con.execute("""
            SELECT count(*) FROM daily_prices p JOIN cur c USING (security_id)
            WHERE p.file_id = ?
              AND (p.open   IS DISTINCT FROM c.open
                OR p.high   IS DISTINCT FROM c.high
                OR p.low    IS DISTINCT FROM c.low
                OR p.close  IS DISTINCT FROM c.close
                OR p.volume IS DISTINCT FROM c.volume)""", [file_id]).fetchone()[0]
        n_add = con.execute("""
            SELECT count(*) FROM cur c WHERE NOT EXISTS
                (SELECT 1 FROM daily_prices p WHERE p.security_id = c.security_id
                   AND p.trade_date = ?)""", [trade_date]).fetchone()[0]

        con.execute("""
            DELETE FROM daily_prices
            WHERE file_id = ? AND security_id NOT IN (SELECT security_id FROM cur)
        """, [file_id])
        con.execute("""
            UPDATE daily_prices AS p
            SET open = c.open, high = c.high, low = c.low, close = c.close,
                volume = c.volume
            FROM cur c
            WHERE p.security_id = c.security_id AND p.file_id = ?
              AND (p.open   IS DISTINCT FROM c.open
                OR p.high   IS DISTINCT FROM c.high
                OR p.low    IS DISTINCT FROM c.low
                OR p.close  IS DISTINCT FROM c.close
                OR p.volume IS DISTINCT FROM c.volume)
        """, [file_id])
        con.execute("""
            INSERT INTO daily_prices
            SELECT c.security_id, ?, c.open, c.high, c.low, c.close, c.volume, ?
            FROM cur c WHERE NOT EXISTS
                (SELECT 1 FROM daily_prices p WHERE p.security_id = c.security_id
                   AND p.trade_date = ?)
        """, [trade_date, file_id, trade_date])
        con.execute("UPDATE import_files SET row_count = ?, loaded_at = now() "
                    "WHERE file_id = ?", [rows, file_id])
        con.commit()
    except BaseException:
        con.rollback()
        raise
    unchanged = rows - n_upd - n_add
    return (f"synced: {n_add} added, {n_upd} updated, {n_del} deleted, "
            f"{unchanged} unchanged")


SPLIT_RATIOS = (2, 3, 4, 5, 6, 8, 10, 15, 20, 25, 30, 40, 50, 75, 100, 200, 500, 1000)
SPLIT_TOLERANCE = 1.15            # price ratio within +-15% of a split ratio
SPLIT_TOLERANCE_SMALL = 1.06      # ... but +-6% for ratios below 10: ordinary
                                  # big moves are easily mistaken for 2:1 / 3:1
DOLLAR_VOLUME_RANGE = (0.5, 2.0)  # price_ratio * volume_ratio must stay in here


def detect_splits(con):
    """Refresh the 'detected' rows of `splits` from daily_prices. Compares each
    security's day with its previous day that has data. Manual rows and
    rejected rows are never changed. Returns (active detected, new this run)."""
    candidates = ", ".join(f"({n})" for n in SPLIT_RATIOS)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE found AS
        WITH p AS (
            SELECT security_id, trade_date, close, volume,
                   lag(trade_date) OVER w AS prev_trade_date,
                   lag(close)      OVER w AS prev_close,
                   lag(volume)     OVER w AS prev_volume
            FROM daily_prices
            WINDOW w AS (PARTITION BY security_id ORDER BY trade_date)
        ),
        r AS (
            SELECT *, close / prev_close AS price_ratio,
                   volume * 1.0 / prev_volume AS volume_ratio,
                   CASE WHEN close > prev_close THEN 'reverse' ELSE 'forward' END AS kind,
                   greatest(close / prev_close, prev_close / close) AS magnitude
            FROM p
            WHERE prev_close > 0 AND close > 0 AND prev_volume > 0 AND volume > 0
        )
        SELECT r.security_id, r.trade_date, r.prev_trade_date, r.kind,
               c.ratio::DOUBLE AS ratio, r.prev_close, r.close,
               r.price_ratio, r.volume_ratio
        FROM r JOIN (VALUES {candidates}) AS c(ratio)
          ON abs(ln(r.magnitude / c.ratio))
             <= ln(CASE WHEN c.ratio < 10 THEN {SPLIT_TOLERANCE_SMALL}
                        ELSE {SPLIT_TOLERANCE} END)
        WHERE r.price_ratio * r.volume_ratio
              BETWEEN {DOLLAR_VOLUME_RANGE[0]} AND {DOLLAR_VOLUME_RANGE[1]}
        QUALIFY row_number() OVER (PARTITION BY r.security_id, r.trade_date
                                   ORDER BY abs(ln(r.magnitude / c.ratio))) = 1
    """)
    before = con.execute("SELECT count(*) FROM splits WHERE source = 'detected'"
                         ).fetchone()[0]
    # drop detected rows that are no longer found (keeps rejected ones)
    con.execute("""
        DELETE FROM splits WHERE source = 'detected' AND status = 'active'
          AND (security_id, trade_date) NOT IN
              (SELECT security_id, trade_date FROM found)""")
    con.execute("""
        INSERT INTO splits (security_id, trade_date, factor, source, status,
                            prev_close, close, price_ratio, volume_ratio)
        SELECT security_id, trade_date,
               CASE WHEN kind = 'forward' THEN ratio ELSE 1.0 / ratio END,
               'detected', 'active', prev_close, close, price_ratio, volume_ratio
        FROM found
        WHERE (security_id, trade_date) NOT IN
              (SELECT security_id, trade_date FROM splits)""")
    after = con.execute("SELECT count(*) FROM splits WHERE source = 'detected' "
                        "AND status = 'active'").fetchone()[0]
    new = con.execute("SELECT count(*) FROM splits WHERE source = 'detected'"
                      ).fetchone()[0] - before
    return after, max(new, 0)


def parse_ratio(text):
    """'1:50' -> 0.02 ; '4:1' -> 4.0 ; '4' -> 4.0  (NEW shares : OLD shares)."""
    try:
        new, _, old = text.partition(":")
        factor = float(new) / float(old or 1)
    except ValueError:
        raise argparse.ArgumentTypeError(f"bad ratio {text!r}; use NEW:OLD, e.g. 1:50")
    if factor <= 0 or factor == 1:
        raise argparse.ArgumentTypeError("ratio must be positive and not 1:1")
    return factor


def manage_split(con, args):
    """--add-split / --reject-split; returns a message for the user."""
    if args.add_split:
        ticker, day, ratio = args.add_split
        ticker = ticker.upper().replace(".", "-")
        sid = con.execute("SELECT security_id FROM securities WHERE ticker = ?",
                          [ticker]).fetchone()
        if not sid:
            return f"Unknown ticker {ticker}."
        day = datetime.strptime(day, "%Y-%m-%d").date()
        factor = parse_ratio(ratio)
        con.execute("DELETE FROM splits WHERE security_id = ? AND trade_date = ?",
                    [sid[0], day])
        con.execute("INSERT INTO splits (security_id, trade_date, factor, source) "
                    "VALUES (?, ?, ?, 'manual')", [sid[0], day, factor])
        return f"Added split {ticker} {day} factor {factor:g} ({ratio})."
    ticker, day = args.reject_split
    ticker = ticker.upper().replace(".", "-")
    day = datetime.strptime(day, "%Y-%m-%d").date()
    row = con.execute(
        "SELECT sp.source FROM splits sp JOIN securities s USING (security_id) "
        "WHERE s.ticker = ? AND sp.trade_date = ?", [ticker, day]).fetchone()
    if not row:
        return f"No split recorded for {ticker} on {day}."
    if row[0] == "manual":
        con.execute("DELETE FROM splits WHERE trade_date = ? AND security_id = "
                    "(SELECT security_id FROM securities WHERE ticker = ?)", [day, ticker])
        return f"Removed manual split {ticker} {day}."
    con.execute("UPDATE splits SET status = 'rejected' WHERE trade_date = ? AND "
                "security_id = (SELECT security_id FROM securities WHERE ticker = ?)",
                [day, ticker])
    return f"Rejected detected split {ticker} {day}; it is no longer applied."


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("files", nargs="*",
                    help="CSV files to add or sync (default: all stock-*.csv, "
                         "skipping those already loaded)")
    ap.add_argument("--db", default=app_config.get("database.file", "nasdaq.duckdb"),
                    help="database file")
    ap.add_argument("--no-listings", action="store_true",
                    default=bool(app_config.get("loader.no_listings", False)),
                    help="do not download symbol lists (names/exchanges stay NULL)")
    ap.add_argument("--reload", metavar="CSV",
                    help="delete everything stored for the day of this CSV file "
                         "(prices and import record) and load the file again")
    ap.add_argument("--add-split", nargs=3, metavar=("TICKER", "DATE", "NEW:OLD"),
                    help="record a split, e.g. DPU 2026-12-17 1:50")
    ap.add_argument("--reject-split", nargs=2, metavar=("TICKER", "DATE"),
                    help="stop applying a detected split (or remove a manual one)")
    args = ap.parse_args()

    if args.add_split or args.reject_split:
        con = duckdb.connect(args.db)
        init_db(con)
        message = manage_split(con, args)
        con.close()
        print(message)
        return

    files = []
    for pattern in ([args.reload] if args.reload else args.files or ["stock-*.csv"]):
        # expand wildcards ourselves
        files += glob.glob(pattern) if any(c in pattern for c in "*?[") else [pattern]
    files = sorted(set(files))
    if not files:
        sys.exit("No CSV files found.")
    missing = [f for f in files if not Path(f).is_file()]
    if missing:
        sys.exit(f"File not found: {', '.join(missing)}")

    con = duckdb.connect(args.db)
    init_db(con)

    listings = pd.DataFrame(columns=["ticker", "listed_symbol", "name",
                                     "exchange_code", "security_type"])
    if not args.no_listings:
        try:
            print("Downloading symbol lists...")
            listings = fetch_listings()
        except requests.RequestException as e:
            print(f"Warning: could not download symbol lists ({e}); new "
                  f"securities will have no name/exchange.")
    con.register("listings", listings)

    failed = 0
    for path in files:
        try:
            trade_date = file_date(path)
            result = load_file(con, path, trade_date, sync=bool(args.files),
                               reload=bool(args.reload))
        except Exception as e:   # one bad file must not stop the others
            result = f"FAILED: {e}"
        failed += result.startswith("FAILED")
        print(f"  {Path(path).name}: {result}")

    try:
        active, new = detect_splits(con)
        print(f"  detected splits: {active} active ({new} new); see the "
              f"`splits` table / `analyze.py splits`")
    except Exception as e:
        failed += 1
        print(f"  split detection FAILED: {e}")
    n_days, n_sec, n_rows = con.execute(
        "SELECT (SELECT count(*) FROM trading_days), (SELECT count(*) FROM securities), "
        "(SELECT count(*) FROM daily_prices)").fetchone()
    print(f"{args.db}: {n_days} days, {n_sec} securities, {n_rows} price rows")
    con.close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
