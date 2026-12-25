@echo off
rem Start the remote-control host with the saved pairing (v0.5.0+).
rem Run this through host_hidden.vbs so no window appears.
setlocal
set "ROOT=%~dp0.."
if not exist "%LOCALAPPDATA%\RemoteControl" mkdir "%LOCALAPPDATA%\RemoteControl"
set "LOG=%LOCALAPPDATA%\RemoteControl\host.log"
rem Rotate the log when it grows past 5 MB (one old file kept).
if exist "%LOG%" (
  for %%A in ("%LOG%") do if %%~zA GTR 5242880 move /Y "%LOG%" "%LOG%.1" >nul
)

if not exist "%ROOT%\.venv\Scripts\python.exe" (
  echo [start_host] Python environment missing at "%ROOT%\.venv". Run scripts\setup_windows.ps1 first. >> "%LOG%"
  exit /b 1
)

cd /d "%ROOT%\agent"
rem Use --capture auto so the host falls back to mss when DXGI is not available.
"%ROOT%\.venv\Scripts\python.exe" -u -m remotecontrol host --bind 0.0.0.0 --port 47800 --fps 60 --capture auto --injector win >> "%LOG%" 2>&1
