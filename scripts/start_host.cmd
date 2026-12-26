@echo off
rem Start the remote-control host with the saved pairing (v0.5.0+).
rem Run this through host_hidden.vbs so no window appears.
rem Since 0.7.0 this also starts the wake helper, unless setup turned it off
rem (helper_disabled.flag in %LOCALAPPDATA%\RemoteControl).
setlocal
set "ROOT=%~dp0.."
if not exist "%LOCALAPPDATA%\RemoteControl" mkdir "%LOCALAPPDATA%\RemoteControl"
set "LOG=%LOCALAPPDATA%\RemoteControl\host.log"
set "HLOG=%LOCALAPPDATA%\RemoteControl\helper.log"
set "HELPER_OFF=%LOCALAPPDATA%\RemoteControl\helper_disabled.flag"
rem Rotate the logs when they grow past 5 MB (one old file kept).
if exist "%LOG%" (
  for %%A in ("%LOG%") do if %%~zA GTR 5242880 move /Y "%LOG%" "%LOG%.1" >nul
)
if exist "%HLOG%" (
  for %%A in ("%HLOG%") do if %%~zA GTR 5242880 move /Y "%HLOG%" "%HLOG%.1" >nul
)

if not exist "%ROOT%\.venv\Scripts\python.exe" (
  echo [start_host] Python environment missing at "%ROOT%\.venv". Run scripts\setup_windows.ps1 first. >> "%LOG%"
  exit /b 1
)

cd /d "%ROOT%\agent"
set "HELPER_FLAG="
if exist "%HELPER_OFF%" set "HELPER_FLAG=--no-helper"

rem Wake helper on UDP 47822: a normal user process, no window, no admin.
if not exist "%HELPER_OFF%" (
  start "" /b "%ROOT%\.venv\Scripts\python.exe" -u -m remotecontrol helper >> "%HLOG%" 2>&1
)

rem Use --capture auto so the host falls back to mss when DXGI is not available.
"%ROOT%\.venv\Scripts\python.exe" -u -m remotecontrol host --bind 0.0.0.0 --port 47800 --fps 60 --capture auto --injector win %HELPER_FLAG% >> "%LOG%" 2>&1
