@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_py.bat"
title Auto Marketplace
echo Auto Marketplace: http://127.0.0.1:8090/cargar
echo No cierres esta ventana mientras uses la pagina.
start "" http://127.0.0.1:8090/cargar
"%PY%" -u app.py
pause
