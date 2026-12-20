@echo off
rem Optional: installs the R package euptf2 (euptfv2 PTF, first choice in Europe).
rem Needs R for Windows (https://cloud.r-project.org/bin/windows/base/) and a first run of start_windows.bat.
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
    echo Run start_windows.bat once first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m soilbuilder setup-r
pause
