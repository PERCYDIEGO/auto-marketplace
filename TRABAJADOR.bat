@echo off
rem Trabajador de la PC para el panel en internet: lanza lo que pidas desde el celular (publicar, precios, mensajes).
rem Dejalo abierto. Solo trabaja si el modo nube esta activo (AM_NUBE=1 en .secretos/auto-marketplace.env).
cd /d "%~dp0"
call "%~dp0_py.bat"
title Auto Marketplace - trabajador
"%PY%" -u trabajador.py
pause
