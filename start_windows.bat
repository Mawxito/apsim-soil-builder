@echo off
rem APSIM Soil Builder - start on Windows (double-click this file).
rem First run: creates the Python environment in .venv and installs the packages (a few minutes).
rem Next runs: starts the app at http://127.0.0.1:8765 and opens it in your browser.
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if exist ".venv\Scripts\python.exe" goto run

echo === First run: creating the Python environment (.venv) ===
set "PY="
for %%V in (3.12 3.13 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo.
    echo Python 3.10 to 3.13 was not found.
    echo Install Python 3.12 from https://www.python.org/downloads/windows/
    echo ^(tick "Add python.exe to PATH"^), or run in PowerShell:  winget install Python.Python.3.12
    echo Then double-click start_windows.bat again.
    pause
    exit /b 1
)
echo Using: %PY%
%PY% -m venv .venv || goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
echo.
echo Optional: to get euptfv2 ^(first-choice PTF in Europe^), install R from
echo https://cloud.r-project.org/bin/windows/base/ then run setup_r_windows.bat once.
echo.

:run
echo === APSIM Soil Builder: http://127.0.0.1:8765  (close this window or press Ctrl+C to stop) ===
start "" /b cmd /c "timeout /t 4 /nobreak >nul & start "" http://127.0.0.1:8765"
".venv\Scripts\python.exe" -m soilbuilder serve --port 8765 --studies studies
pause
exit /b 0

:fail
echo.
echo Installation failed. Delete the .venv folder and double-click start_windows.bat again.
echo If it fails again, send the messages above.
pause
exit /b 1
