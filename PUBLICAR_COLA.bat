@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_py.bat"
title Auto Marketplace - publicando
rem Importa las carpetas de entrada\ y publica la cola con pausas.
"%PY%" -u publicar_marketplace.py %*
echo.
echo Puedes cerrar esta ventana.
timeout /t 60
