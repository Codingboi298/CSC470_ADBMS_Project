@echo off
rem Double-click to stop CRLP. The data is kept.
setlocal
title Stop CRLP
cd /d "%~dp0"

docker version >nul 2>nul
if errorlevel 1 (
    echo Docker is not running, so the project is already stopped.
    ping -n 6 127.0.0.1 >nul
    exit /b 0
)
call "%~dp0crlp.cmd" stop
if errorlevel 1 (
    echo.
    echo The project could not be stopped. See the message above.
    pause
    exit /b 1
)
echo.
echo CRLP is stopped. Your data is kept. To start it again, double-click start.bat
ping -n 6 127.0.0.1 >nul
exit /b 0
