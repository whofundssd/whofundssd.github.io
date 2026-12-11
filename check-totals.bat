@echo off
rem Double-click to build the totals report and open it in your browser.
cd /d "%~dp0"
where py >nul 2>nul && (py -3 fetch\totals_report.py --open) || (python fetch\totals_report.py --open)
pause
