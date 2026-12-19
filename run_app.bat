@echo off
cd /d "%~dp0"
python -c "import PySide6, pyqtgraph, yfinance, tzdata" 2>nul || python -m pip install -r requirements.txt
start "" pythonw scanner_app.py
