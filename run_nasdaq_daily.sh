
#!/bin/bash

set -Eeuo pipefail

# Project directory
PROJECT_DIR="$HOME/Projects/Nasdaq"
cd "$PROJECT_DIR"

# Activate virtual environment
source "$HOME/venv/bin/activate"

# Create logs directory
mkdir -p "$PROJECT_DIR/logs"

# Daily log
LOGFILE="$PROJECT_DIR/logs/nasdaq_$(date +%Y-%m-%d).log"

# Prevent overlapping executions
exec 9>"$PROJECT_DIR/nasdaq_daily.lock"
if ! flock -n 9; then
    echo "$(date): Another execution is already running. Exiting."
    exit 1
fi

# Redirect stdout and stderr to logfile
exec >> "$LOGFILE" 2>&1

START_TIME=$(date +%s)

echo "=========================================="
echo "Execution started: $(date)"
echo "=========================================="

# Yesterday's date
YESTERDAY=$(date -d yesterday +%Y-%m-%d)

# Run Nasdaq analysis (may take ~1 hour)
echo "$(date): Starting Nasdaq_Daily.py for $YESTERDAY"
python -u Nasdaq_Daily.py --date "$YESTERDAY"

echo "$(date): Nasdaq_Daily.py completed successfully"

# Load CSV into database only after successful analysis
echo "$(date): Starting load_csv_to_db.py"
python -u load_csv_to_db.py

echo "$(date): Database loading completed successfully"

END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))

echo "=========================================="
echo "Execution completed: $(date)"
echo "Total duration: $((DURATION / 60)) minutes"
echo "=========================================="

deactivate

