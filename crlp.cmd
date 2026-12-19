@echo off
rem Windows launcher: runs scripts\crlp.ps1 without changing the execution policy
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\crlp.ps1" %*
