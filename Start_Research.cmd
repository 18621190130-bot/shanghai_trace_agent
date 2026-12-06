@echo off
setlocal
cd /d "%~dp0"
python research_server.py %*
if errorlevel 1 (
    echo Research could not start. See the error above and docs/RESEARCH_PROTOTYPE.md.
    pause
)
endlocal
