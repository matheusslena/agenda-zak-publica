@echo off
setlocal enableextensions
chcp 65001 >nul
cd /d "%~dp0"
title Agenda HUD

if not exist ".venv\Scripts\python.exe" call :preparar
if errorlevel 1 goto :erro
if not exist "hud.env" call :configurar

call ".venv\Scripts\activate.bat"
python manage.py migrate --noinput
if errorlevel 1 goto :erro
python manage.py backup
echo.
echo Agenda HUD em http://127.0.0.1:8000  (Ctrl+C para parar)
start "" /b cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8000/"
python manage.py runserver 127.0.0.1:8000
goto :fim

:preparar
echo Primeira execucao: preparando o ambiente (leva alguns minutos)...
py -3.13 -m venv .venv
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
exit /b %errorlevel%

:configurar
".venv\Scripts\python.exe" -c "import secrets;print('HUD_SECRET_KEY='+secrets.token_urlsafe(48))" > hud.env
echo.
echo Para ligar o Zak, cole a chave da API da Anthropic (ou so Enter para pular).
echo Voce pode mudar depois abrindo o arquivo hud.env no Bloco de Notas.
set APIKEY=
set /p APIKEY=Chave: 
>> hud.env echo HUD_ANTHROPIC_API_KEY=%APIKEY%
exit /b 0

:erro
echo.
echo Algo deu errado. Leia a mensagem acima.
:fim
pause
