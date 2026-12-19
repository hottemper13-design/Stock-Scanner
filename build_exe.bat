@echo off
setlocal
cd /d "%~dp0"
echo.
echo === Stock Scanner: installing build tools and dependencies ===
python --version || (echo Python was not found. Install it from python.org and tick "Add Python to PATH". & pause & exit /b 1)
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller || goto :err
echo.
echo === Building StockScanner.exe (takes a few minutes) ===
python -m PyInstaller --noconfirm --clean --onefile --windowed --name StockScanner --icon app.ico ^
  --collect-data tzdata --collect-all curl_cffi --collect-submodules yfinance ^
  --collect-data pyqtgraph --exclude-module pyqtgraph.examples --add-data assets:assets ^
  --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module tkinter --exclude-module matplotlib ^
  --exclude-module pyqtgraph.opengl --exclude-module OpenGL ^
  scanner_app.py || goto :err
echo.
echo === Creating desktop shortcut ===
set "EXE=%~dp0dist\StockScanner.exe"
set "WORKDIR=%~dp0dist"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Stock Scanner.lnk'; $s = $ws.CreateShortcut($lnk); $s.TargetPath = $env:EXE; $s.WorkingDirectory = $env:WORKDIR; $s.IconLocation = $env:EXE; $s.Save()"
if errorlevel 1 (
  echo Could not create the shortcut automatically. You can still open dist\StockScanner.exe directly.
) else (
  echo A "Stock Scanner" shortcut was added to your desktop.
)
echo.
echo Done!  Your app is at:  %~dp0dist\StockScanner.exe
pause
exit /b 0
:err
echo.
echo Build failed. Scroll up for the error, or run run_app.bat to use the app without building.
pause
exit /b 1
