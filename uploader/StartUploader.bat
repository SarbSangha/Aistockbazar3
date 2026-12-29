@echo off
rem Starts the AIStockBazar Uploader. The first start sets it up, which takes about a minute.
cd /d "%~dp0"
if exist ".venv\ready.txt" goto run
echo Setting up the uploader...
py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv 2>nul || python -m venv .venv
if errorlevel 1 goto nopython
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check "pillow>=11"
if errorlevel 1 goto failed
echo ok> ".venv\ready.txt"
:run
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b 0
:nopython
echo Python is needed. Install it from https://www.python.org/downloads/ and start this again.
pause
exit /b 1
:failed
echo The setup did not finish. Check the internet connection and start this again.
pause
exit /b 1
