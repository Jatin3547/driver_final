@echo off
setlocal EnableExtensions
echo FleetGuard safe backend recovery
for /f "delims=" %%P in ('powershell -NoProfile -Command "$c=Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c.OwningProcess }"') do set "PORT_PID=%%P"
if not defined PORT_PID (
    echo [INFO] No process is listening on port 8000.
    exit /b 0
)
echo [INFO] Port 8000 is held by PID %PORT_PID%.
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter 'ProcessId=%PORT_PID%' | Select-Object ProcessId,Name,CommandLine"
set /p "CONFIRM=Type STOP to terminate this process, or press Enter to cancel: "
if /I not "%CONFIRM%"=="STOP" (
    echo [INFO] Cancelled; no process was terminated.
    exit /b 1
)
taskkill /PID %PORT_PID% /T
echo [INFO] Recovery command completed. Start the backend with start_backend.bat.
