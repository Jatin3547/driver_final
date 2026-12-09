@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
set "TS=C:\Program Files\Tailscale\tailscale.exe"
if not exist "%TS%" (echo [ERROR] Tailscale is not installed.& exit /b 1)
"%TS%" status >nul 2>nul
if errorlevel 1 (echo [ERROR] Tailscale is offline or not authenticated.& exit /b 1)
for /f "tokens=*" %%I in ('"%TS%" ip -4') do set "TS_IP=%%I"
echo [INFO] Checking FleetGuard backend on loopback port 8000...
curl.exe --noproxy "*" --max-time 3 -sS -o NUL http://127.0.0.1:8000/openapi.json
if %ERRORLEVEL% EQU 0 (
    echo [INFO] Healthy backend already running; reusing it.
) else (
    echo [INFO] Starting FleetGuard backend on loopback port 8000...
    start "FLEETGUARD AI Backend" /D "%ROOT%" cmd /c call start_backend.bat
)
echo [INFO] Starting FleetGuard frontend on loopback port 5173...
start "FLEETGUARD Frontend" /D "%ROOT%" cmd /c "set FLEETGUARD_VITE_HOST=127.0.0.1 ^& set FLEETGUARD_ALLOWED_HOSTS=.ts.net ^& npm run dev"
echo.
echo [INFO] Laptop Tailscale IPv4: %TS_IP%
echo [INFO] Local frontend: http://127.0.0.1:5173
echo [INFO] Enable private HTTPS once per tailnet: tailscale serve --bg http://127.0.0.1:5173
echo [INFO] Then use the HTTPS *.ts.net URL shown by: tailscale serve status
echo [INFO] Enter that URL in the Android GPS Tracker and use the driver's one-time pairing code.
echo [INFO] DroidCam: enter the phone's Tailscale 100.x.y.z address and its configured port in Trip setup.
exit /b 0
