@echo off
echo ========================================================
echo  FLEETGUARD - Starting Frontend & AI Backend
echo ========================================================

cd /d "%~dp0"

:: Start backend through the health-aware launcher; it reuses a healthy listener
echo [INFO] Starting or reusing Backend Server...
start "FLEETGUARD AI Backend" cmd /c "call start_backend.bat"

:: Start frontend Vite dev server in current window
echo [INFO] Starting Frontend Dev Server on http://localhost:5173...
npm run dev
