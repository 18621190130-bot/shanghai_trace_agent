@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if not errorlevel 1 (
    python start_local.py %*
) else (
    py -3 start_local.py %*
)
if errorlevel 1 (
    echo.
    echo TraceMate could not start. See the specific error and instructions above.
    pause
)
endlocal
