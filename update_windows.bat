@echo off
rem Updates the code from GitHub (keeps your studies) and the Python packages.
setlocal
cd /d "%~dp0"
where git >nul 2>&1 || (
    echo git is not installed: download the new ZIP from https://github.com/Mawxito/apsim-soil-builder
    echo and copy your "studies" folder into it.
    pause
    exit /b 1
)
git pull || (pause & exit /b 1)
if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -m pip install -r requirements.txt
pause
