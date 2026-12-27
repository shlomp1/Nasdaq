@echo off
cd /d "C:\Users\Administrator\.bob\playground\Nasdaq"
set "PYTHONPATH=C:\Users\Administrator\AppData\Roaming\Python\Python312\site-packages"
"C:\Program Files\Python312\python.exe" analyze.py --web --lan --no-browser --port 8081 --db "C:\Users\Administrator\.bob\playground\Nasdaq\nasdaq.duckdb" >> web_server.log 2>&1
