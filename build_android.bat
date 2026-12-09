@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
set "SDK=%ROOT%.android-tools\android-sdk"
set "JAVA_HOME=C:\Program Files\OpenLogic\jdk-21.0.8.9-hotspot"
set "ANDROID_HOME=%SDK%"
set "ANDROID_SDK_ROOT=%SDK%"
set "GRADLE_USER_HOME=%ROOT%..\fleetguard-gradle-home"
set "PATH=%JAVA_HOME%\bin;%SDK%\platform-tools;%SDK%\cmdline-tools\latest\bin;%PATH%"

if not exist "%JAVA_HOME%\bin\java.exe" (
  echo ERROR: JDK 21 was not found at "%JAVA_HOME%".
  exit /b 1
)
if not exist "%SDK%\platforms\android-35\android.jar" (
  echo ERROR: Android SDK platform android-35 is missing.
  exit /b 1
)
if not exist "%ROOT%android-gps-tracker\gradlew.bat" (
  echo ERROR: Gradle wrapper is missing.
  exit /b 1
)

pushd "%ROOT%android-gps-tracker"
if exist "%ROOT%.android-tools\gradle-8.9\bin\gradle.bat" (
  call "%ROOT%.android-tools\gradle-8.9\bin\gradle.bat" assembleDebug --no-daemon --max-workers=1
) else (
  call gradlew.bat assembleDebug
)
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" goto :failed
if not exist "app\build\outputs\apk\debug\app-debug.apk" goto :failed
for %%F in ("app\build\outputs\apk\debug\app-debug.apk") do echo APK generated: %%~fF (%%~zF bytes)
popd
exit /b 0
:failed
echo ERROR: APK was not generated.
popd
exit /b %RESULT%
