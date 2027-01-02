@echo off
rem Test copy of the website with a made-up Discord sign-in (tools\test_website.mjs).
cd /d "%~dp0"
set "NODE=node"
where node >nul 2>nul
if not errorlevel 1 goto run
rem Without Node.js, the one inside Visual Studio Code does the same job.
set "NODE=%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"
set "ELECTRON_RUN_AS_NODE=1"
if exist "%NODE%" goto run
echo [FAIL] This needs Node.js 22.13 or newer, or Visual Studio Code.
pause
exit /b 1
:run
if not "%~1"=="--no-browser" start "" cmd /c "timeout /t 2 /nobreak >nul & start http://localhost:8080"
"%NODE%" --disable-warning=ExperimentalWarning tools\test_website.mjs
if errorlevel 1 pause
