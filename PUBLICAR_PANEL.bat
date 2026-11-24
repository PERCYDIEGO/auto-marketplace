@echo off
rem Sube el panel de Auto Marketplace a Vercel (https://auto-marketplace-ten.vercel.app)
cd /d "%~dp0"
call "%~dp0_py.bat"
"%PY%" vercel\preparar.py || (pause & exit /b 1)
cd vercel\publica
npx --yes vercel@latest deploy --prod --yes
pause
