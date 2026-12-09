@echo off
setlocal EnableExtensions
set "TS=C:\Program Files\Tailscale\tailscale.exe"
if not exist "%TS%" (
  echo [ERROR] Tailscale is not installed. Install the official client first.
  exit /b 1
)
echo [INFO] Tailscale version:
"%TS%" version
echo.
echo [INFO] Tailscale status:
"%TS%" status
if errorlevel 1 (
  echo [ERROR] Tailscale is not running or this terminal lacks permission to query it.
  echo Run the Tailscale app and sign in, then retry.
  exit /b 1
)
echo.
echo [INFO] Tailscale IPv4:
"%TS%" ip -4
echo.
echo [INFO] To inspect reachability after the phone joins the same tailnet:
echo tailscale ping ^<phone-name-or-100.x.y.z^>
echo.
echo [INFO] Tailscale Serve requires one-time admin-console approval:
echo tailscale serve --bg http://127.0.0.1:5173
exit /b 0
