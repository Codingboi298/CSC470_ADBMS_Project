@echo off
rem Double-click to start CRLP: starts Docker if needed, then the project, then opens the web app
setlocal
title Start CRLP
cd /d "%~dp0"

where docker >nul 2>nul
if errorlevel 1 (
    echo Docker was not found. Install Docker Desktop, then try again.
    goto failed
)
docker version >nul 2>nul
if not errorlevel 1 goto ready

echo Docker is not running. Starting Docker Desktop, this can take a minute or two...
set "DESKTOP="
for /f "delims=" %%D in ('where docker.exe') do if not defined DESKTOP if exist "%%~dpD..\..\Docker Desktop.exe" set "DESKTOP=%%~dpD..\..\Docker Desktop.exe"
if not defined DESKTOP (
    echo Docker Desktop could not be started from here. Start it yourself, then try again.
    goto failed
)
start "" "%DESKTOP%"
set /a TRIES=0
:wait
ping -n 4 127.0.0.1 >nul
docker version >nul 2>nul
if not errorlevel 1 goto ready
set /a TRIES+=1
if %TRIES% lss 60 goto wait
echo Docker did not start within a few minutes. Open Docker Desktop and look for a message there.
goto failed

:ready
call "%~dp0crlp.cmd" start
if errorlevel 1 goto failed
set "PORT=8000"
for /f "tokens=2 delims==" %%P in ('findstr /b "API_PORT=" .env') do set "PORT=%%P"
echo.
echo The web app is open at http://localhost:%PORT%
echo The password of all sample users is APP_PASSWORD in the file .env
echo To stop the project, double-click stop.bat
start "" "http://localhost:%PORT%"
ping -n 9 127.0.0.1 >nul
exit /b 0

:failed
echo.
echo CRLP was not started. See the message above.
pause
exit /b 1
