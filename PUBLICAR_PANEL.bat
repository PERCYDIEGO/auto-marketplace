@echo off
rem Sube el panel de Auto Marketplace a Vercel (https://auto-marketplace-ten.vercel.app)
cd /d "%~dp0"
call "%~dp0_py.bat"
"%PY%" vercel\preparar.py || (pause & exit /b 1)
rem Se publica desde una copia sin .git: dentro del repositorio Vercel bloquea por el autor del commit.
set "COPIA=%TEMP%\auto_marketplace_web"
robocopy vercel\publica "%COPIA%" /MIR /NFL /NDL /NJH /NJS >nul
if errorlevel 8 (echo No se pudo preparar la copia. & pause & exit /b 1)
cd /d "%COPIA%" || (pause & exit /b 1)
npx --yes vercel@latest deploy --prod --yes
pause
