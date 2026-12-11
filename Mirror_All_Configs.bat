@echo off
setlocal
cd /d "%~dp0"

echo ========================================================
echo  SwtorSim - Auto-Mirror All Configs & Rotations
echo ========================================================
"%~dp0tools\pyclean.exe" "%~dp0tools\mirror_config.py" --all %*
echo.
pause
