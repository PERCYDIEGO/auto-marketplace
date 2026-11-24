@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Crea la tarea de Windows "Auto Marketplace": cada 15 minutos revisa Drive (nuevas y cambios de precio) y publica la cola.
rem El horario (8:00-21:00), el tope diario y las pausas los controla config.json.
schtasks /Create /F /TN "Auto Marketplace" /SC MINUTE /MO 15 /TR "\"%~dp0.venv\Scripts\python.exe\" \"%~dp0automatico.py\""
echo.
echo Listo. Para quitarla: schtasks /Delete /TN "Auto Marketplace" /F
pause
