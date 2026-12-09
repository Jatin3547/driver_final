@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
set "ADB=%ROOT%.android-tools\android-sdk\platform-tools\adb.exe"
set "APK=%ROOT%android-gps-tracker\app\build\outputs\apk\debug\app-debug.apk"
if not exist "%ADB%" (echo ERROR: adb is missing. Run build_android.bat first.& exit /b 1)
if not exist "%APK%" (echo ERROR: APK is missing. Run build_android.bat first.& exit /b 1)
"%ADB%" start-server
"%ADB%" devices
echo If the device list is empty, enable Developer Options and USB debugging, reconnect, and authorize this PC.
"%ADB%" install -r "%APK%"
exit /b %ERRORLEVEL%
