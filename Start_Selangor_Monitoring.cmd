@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto localpython
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 goto localpython
py -3 "services\Start_Selangor_Monitoring.py" %*
goto done
:localpython
for /d %%P in ("%USERPROFILE%\AppData\Local\Programs\Python\Python3*") do (
    "%%~fP\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
    if not errorlevel 1 (
        "%%~fP\python.exe" "services\Start_Selangor_Monitoring.py" %*
        goto done
    )
)
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 goto missing
python "services\Start_Selangor_Monitoring.py" %*
goto done
:missing
echo Install Python 3.10 or newer, then run this launcher again.
pause
exit /b 1
:done
set "launch_status=%errorlevel%"
if not "%launch_status%"=="0" pause
exit /b %launch_status%
