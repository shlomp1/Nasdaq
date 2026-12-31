# Nasdaq daily data and analysis

End-of-day prices for US-listed stocks and ETFs (Nasdaq, NYSE, NYSE American, NYSE Arca, Cboe):
download them, load them into a DuckDB database, and analyse them from the command line or a
browser (English / Hebrew).

```
Nasdaq_Daily.py  -->  stock-YYYY-MM-DD.csv  -->  load_csv_to_db.py  -->  nasdaq.duckdb  -->  analyze.py
   (download)            (one file per day)            (load)              (database)       (analyses, --web)
```

## Install

Python 3.10 or newer.

```powershell
pip install requests pandas yfinance duckdb
```

| Package | Used by |
|---|---|
| `requests`, `pandas`, `yfinance` | `Nasdaq_Daily.py` (`yfinance` only for the Yahoo source) |
| `duckdb`, `pandas`, `requests` | `load_csv_to_db.py` |
| `duckdb`, `pandas` | `analyze.py`, `analyze_web.py` |

## `setup_db.ps1` - first-time database setup

Run this once on a new machine (or any time; it is safe to repeat):

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_db.ps1
powershell -ExecutionPolicy Bypass -File .\setup_db.ps1 -Db D:\data\nasdaq.duckdb   # another database path
```

1. Installs `duckdb`, `pandas` and `requests` with `pip` if any of them is missing (Python must already be installed).
2. Creates `nasdaq.duckdb` (next to the script, or the `-Db` path) with all tables and views, using `CREATE ... IF NOT EXISTS`.
   An existing database and its data are **never deleted or overwritten**.
3. If `stock-*.csv` files are in the current folder, asks whether to load them (Y/N). Loading skips files that are
   already in the database.

## Typical workflow

```powershell
python Nasdaq_Daily.py --from 2026-12-01              # 1. download every weekday up to the last trading day
python load_csv_to_db.py                              # 2. load the new CSV files into nasdaq.duckdb
python analyze.py top-investments --top 20            # 3a. analyse on the command line
python analyze.py --web                               # 3b. ...or in the browser: http://localhost:8081
```

---

## `Nasdaq_Daily.py` - download daily prices

Downloads one record per ticker (date, open, high, low, close, volume) and saves it as
`stock-YYYY-MM-DD.csv` in the current folder, named after the trading day of the data.

- **Source:** Nasdaq's own historical-quote API (unofficial, may change or rate-limit). Every symbol it
  does not return, or all of them when it is blocked, is fetched from Yahoo Finance at the end of the same run.
- **Resumable:** every record is appended to the CSV as soon as it arrives. If the run is killed, run the
  same command again; tickers already in the file are skipped.
- **Ranges:** `--from`/`--to` download every weekday in the range, one file per day. Market holidays leave no file.
- **Speed:** `--rate` is the maximum requests per second (default 2; a full run of about 4,500 tickers takes
  roughly 38 minutes at 2/s). Rates above about 5/s risk being blocked.

```powershell
python Nasdaq_Daily.py                                   # last trading day, all listed symbols
python Nasdaq_Daily.py --list nasdaq                     # only Nasdaq-listed (skip NYSE etc.)
python Nasdaq_Daily.py --rate 1                          # slower: 1 request per second
python Nasdaq_Daily.py --date 2026-12-10                 # a specific past day
python Nasdaq_Daily.py --from 2026-12-03 --to 2026-12-09 # every weekday in the range
python Nasdaq_Daily.py --from 2026-12-03                 # from that day to the last trading day
python Nasdaq_Daily.py AAPL MSFT NVDA                    # only these tickers
python Nasdaq_Daily.py --source yahoo                    # use Yahoo instead of Nasdaq
python Nasdaq_Daily.py --refill --source yahoo           # fill gaps in ALL existing day files
python Nasdaq_Daily.py --date 2026-12-10 --retry-nodata --source yahoo
```

| Option | Meaning |
|---|---|
| `TICKER ...` | only these tickers (default: all listed) |
| `--list all\|nasdaq\|other` | which symbol lists to download (default `all`) |
| `--date`, `--from`, `--to` | a single day, or a range (`--to` needs `--from`) |
| `--source nasdaq\|yahoo` | data source (default `nasdaq`, with Yahoo as the fallback) |
| `--rate N` | max requests per second for the Nasdaq source |
| `--retry-nodata` | forget the saved "no data" list for the day and ask Yahoo again |
| `--refill` | process every existing `stock-*.csv` day and fill in missing tickers |

---

## `load_csv_to_db.py` - build and update the database

Loads the `stock-*.csv` files into a DuckDB database (`nasdaq.duckdb`), creating the schema on the first run.

- **Without file arguments:** every `stock-*.csv` is scanned and files already loaded are skipped.
- **With file arguments:** the file is synced with the database. Rows that left the CSV are deleted, changed
  rows are updated and new rows are added.
- **Names and exchanges:** taken from Nasdaq's symbol lists. Tickers not found there, or when offline, are
  stored with empty name and exchange.
- **Splits:** prices are stored as traded, so a split looks like a price jump. After loading, days where the
  price moved by a common split ratio while the dollar volume stayed about equal are recorded in the `splits`
  table as `detected`. Analyses use split-adjusted prices (`v_adjusted_prices`) built from the active splits.

```powershell
python load_csv_to_db.py                                    # load new stock-*.csv, skip loaded
python load_csv_to_db.py stock-2026-12-10.csv               # add or sync this file
python load_csv_to_db.py "stock-*.csv"                      # sync all matching files
python load_csv_to_db.py a.csv b.csv --db other.duckdb      # another database file
python load_csv_to_db.py --no-listings                      # do not download symbol lists
python load_csv_to_db.py --add-split DPU 2026-12-17 1:50    # record a 1-for-50 reverse split
python load_csv_to_db.py --add-split AAPL 2026-06-09 4:1    # record a 4-for-1 split
python load_csv_to_db.py --reject-split FOFO 2026-12-15     # a detected split that is not real
```

For `--add-split`, `DATE` is the first day trading at the post-split price and `NEW:OLD` is shares after per
shares before. Detection never overrides your manual entries or rejections.

Main tables: `exchanges`, `security_types`, `securities`, `trading_days`, `import_files`, `daily_prices`,
`splits`; views: `v_daily_prices` (as traded) and `v_adjusted_prices` (split-adjusted).

---

## `analyze.py` - analyses (command line and web)

Runs analyses on the database and prints a table. Dates are inclusive and default to the first and last day
in the database.

```powershell
python analyze.py list                                   # show the available analyses
python analyze.py top-investments --from 2026-12-10 --to 2026-12-14
python analyze.py top-investments --top 25 --type stock etf --exchange NYSE Nasdaq
python analyze.py top-growth --type stock --min-price 5 --min-days 4
python analyze.py screen --type stock --min-score 6 --csv screen.csv
python analyze.py reversal-detection --min-signals 3 --min-price 5
```

**Options common to every analysis:** `--db FILE`, `--from DATE`, `--to DATE`, `--csv FILE` (also save the result).
Most ranking analyses also take `--top N`, `--type stock etf warrant right unit unknown` and `--exchange NAME ...`.

| Analysis | What it does |
|---|---|
| `top-investments` | Top N symbols by total dollar value traded (sum of close x volume) in the range, with the current (last) price. |
| `top-growth` | Top N symbols by percentage growth of the split-adjusted close, from their first to their last day with data. Options: `--min-days`, `--min-price`, `--raw-prices`, `--full-range`. |
| `splits` | The stock splits applied to prices: detected and manual, active or rejected. |
| `data-quality` | Per trading day: rows loaded, and symbols missing on that day although they have data before and after. |
| `screen` | Technical screen with 9 criteria on split-adjusted prices: trend (moving averages), momentum, relative strength vs a benchmark, volume, breakout, volatility, risk, liquidity, consistency. Shows the score and every criterion as Y/N. Options include `--sma`, `--momentum`, `--benchmark`, `--min-score`. |
| `reversal` | Symbols that fell from Z to Y trading days ago and have risen since, with a last close above a minimum. Options: `--fall-days`, `--rise-days`, `--min-price`. |
| `range-position` | Distance of the last close from the high and the low of the range, plus a signal: `near_high`, `recovering`, `bottoming` or `diving`. Options: `--trend-days`, `--min-drop`, `--min-bounce`, `--signal`. |
| `reversal-detection` | Six reversal signals per symbol: a multi-week decline followed by rising days, a higher low after a new low, a daily down-to-up turn, price up on rising volume, a breakout above a moving average (default 20 days), and a fast average (default 20) crossing above a slow one (default 50). Options: `--decline-weeks`, `--up-days`, `--breakout-sma`, `--cross-fast`, `--cross-slow`, `--lookback`, `--min-signals`. |

Run `python analyze.py <analysis> --help` for every option of an analysis.

### Web interface

```powershell
python analyze.py --web                                  # http://localhost:8081
python analyze.py --web --lan                            # also reachable from the local network
python analyze.py --web --lan --no-browser               # same, without opening a browser
python analyze.py screen --web --port 9000 --db other.duckdb   # open on `screen`
```

- A menu lists every analysis, and each analysis gets an option form generated from its command-line options.
- Results are sortable tables (green = good, yellow = borderline, red = bad) with a CSV download.
  Every ticker links to a candlestick chart with volume and daily values.
- The language (English / Hebrew, right-to-left) is chosen with the switch at the top of the menu,
  or with `?lang=he` / `?lang=en`. Dates are shown as dd/mm/yyyy with a calendar picker.
- The exchange option is a multi-select dropdown with "select all".
- **There is no login.** With `--lan`, anyone on the local network can read the data and run analyses.
  The database is opened read-only for every request.

### Adding an analysis

Write `function(con, args) -> DataFrame`, optionally an `add_args(parser)` for its own options, and register
it with `@analysis(name, description, add_args)` in `analyze.py`. It appears in the command line and in the
web menu automatically. Hebrew texts for the web interface are in `analyze_i18n.py`; anything without a
translation is shown in English.

---

## Other files

| File | Purpose |
|---|---|
| `setup_db.ps1` | Installs the Python packages, creates the database tables if missing and optionally loads the CSV files (see above). |
| `analyze_web.py` | The web server and page rendering used by `analyze.py --web`. Not run directly. |
| `analyze_i18n.py` | English / Hebrew texts for the web interface. |
| `app_config.py` | Reads `config.json` for the other scripts. |
| `config.json` | Default values of every tool (see below). |

## `config.json` - default values

Every default lives in `config.json` next to the scripts, so you can change them without editing code.
A command-line option always wins over the file. A missing key, or `null`, falls back to the built-in default,
so the file can be trimmed to just the values you change. Changes apply the next time a program starts
(restart the web server after editing). Set the `NASDAQ_CONFIG` environment variable to use another file.

| Section | Contents |
|---|---|
| `database` | `file`: database path (default `nasdaq.duckdb`) |
| `web` | `port`, `lan`, `open_browser`, `default_language` (`en` / `he`), `chart_default_days`, `chart_max_days` |
| `analyze.common` | `top`, `date_from`, `date_to`, `types`, `exchanges` for all analyses |
| `analyze.<analysis>` | every option of that analysis, e.g. `analyze.screen.sma`, `analyze.reversal-detection.breakout_sma` |
| `download` | `list`, `source`, `rate`, `workers`, `retries`, timeouts, Yahoo batch sizes and pauses, and the `urls` |
| `loader` | `no_listings` |

Example: make the web server listen on the network on port 9000, show Hebrew by default, and use a 30-day
breakout average.

```json
{
  "web": { "port": 9000, "lan": true, "default_language": "he" },
  "analyze": { "reversal-detection": { "breakout_sma": 30 } }
}
```

## Data notes

- The data comes from unofficial sources. Check it before relying on it for decisions.
- Split detection is heuristic. A very large one-day price drop can be a real split the detection missed;
  record it with `load_csv_to_db.py --add-split`.
- The CSV files, the `*.txt` files and `nasdaq.duckdb` are not stored in this repository (see `.gitignore`).
  Build the database with `setup_db.ps1` and the workflow above.
