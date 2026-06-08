@echo off
REM PsYcGoD IP Tracker watchdog.
REM Keeps ip_monitor.py running and restarts it after crashes or exits.
REM Stop it with: close the console window, or Ctrl+C twice.

title PsYcGoD IP Tracker - By PsYcGoD AI^&ML
cd /d "%~dp0"

:loop
echo.
echo ============================================================
echo  PsYcGoD IP Tracker
echo  By - PsYcGoD AI^&ML
echo ============================================================
echo Starting ip_monitor.py
python ip_monitor.py
echo.
echo Restarting monitor in 5 seconds...
timeout /t 5 /nobreak >nul
goto loop
