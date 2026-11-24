@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Creando el entorno de Auto Marketplace (una sola vez)...
py -3 -m venv .venv || python -m venv .venv
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
".venv\Scripts\python.exe" -m playwright install chromium
echo.
echo Listo. Abre INICIAR.bat
pause
