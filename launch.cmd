@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 goto python_launcher
where python >nul 2>nul
if not errorlevel 1 goto python_executable
echo RouteFlip requires Python 3.10+ and the installed Electron desktop runtime.
echo Install Python and enable its launcher or add Python to PATH.
pause
exit /b 1

:python_launcher
py -3 "%~dp0routeflip.py" %*
goto finished

:python_executable
python "%~dp0routeflip.py" %*

:finished
set "result=%errorlevel%"
if not "%result%"=="0" pause
exit /b %result%
