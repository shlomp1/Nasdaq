# Sets up the Nasdaq DuckDB database:
#   1. installs the Python packages (duckdb, pandas, requests) if they are missing
#   2. creates nasdaq.duckdb and the required tables/views if they do not exist
#      (an existing database and its data are NEVER deleted or overwritten)
#   3. if stock-*.csv files exist in the current folder, asks whether to load them
#
#   powershell -ExecutionPolicy Bypass -File .\setup_db.ps1
#   powershell -ExecutionPolicy Bypass -File .\setup_db.ps1 -Db D:\data\nasdaq.duckdb
param(
    [string]$Db = ""
)

$ErrorActionPreference = "Continue"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Db) { $Db = Join-Path $Here "nasdaq.duckdb" }
$Db = [System.IO.Path]::GetFullPath($Db)

# ---- Python ---------------------------------------------------------------
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw "Python 3.10+ is required but was not found in PATH." }
$python = $python.Source

# ---- 1. packages ----------------------------------------------------------
& $python -c "import duckdb, pandas, requests" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing duckdb, pandas, requests ..."
    & $python -m pip install duckdb pandas requests
    if ($LASTEXITCODE -ne 0) { throw "pip install failed." }
} else {
    Write-Host "Python packages are already installed."
}

# ---- 2. database and tables (CREATE ... IF NOT EXISTS only) ----------------
if (Test-Path -LiteralPath $Db) {
    Write-Host "Database exists - keeping it as is: $Db"
} else {
    Write-Host "Creating database: $Db"
}
$init = @"
import sys
sys.path.insert(0, sys.argv[1])
import duckdb, load_csv_to_db
con = duckdb.connect(sys.argv[2])
load_csv_to_db.init_db(con)
tables = [r[0] for r in con.execute('SELECT table_name FROM information_schema.tables ORDER BY 1').fetchall()]
print('Tables/views: ' + ', '.join(tables))
con.close()
"@
& $python -c $init $Here $Db
if ($LASTEXITCODE -ne 0) { throw "Creating the tables failed." }

# ---- 3. optionally load the CSV files in the current folder ---------------
$csv = @(Get-ChildItem -Path (Get-Location) -Filter "stock-*.csv" -File -ErrorAction SilentlyContinue)
if ($csv.Count -eq 0) {
    Write-Host "No stock-*.csv files in $(Get-Location) - nothing to load."
    return
}
$answer = Read-Host "Found $($csv.Count) CSV file(s) in $(Get-Location). Load them into the database? (Y/N)"
if ($answer -match '^(y|yes)$') {
    # files already loaded are skipped; nothing is deleted
    & $python (Join-Path $Here "load_csv_to_db.py") --db $Db
    if ($LASTEXITCODE -ne 0) { Write-Warning "The loader reported errors (exit code $LASTEXITCODE)." }
} else {
    Write-Host "Skipped loading CSV files."
}
