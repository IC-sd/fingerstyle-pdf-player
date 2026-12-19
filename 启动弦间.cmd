@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "release\弦间\弦间.exe" (
  start "" "release\弦间\弦间.exe"
  exit /b 0
)
call npm start
if errorlevel 1 pause
