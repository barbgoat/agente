@echo off
REM Corre a bateria de testes da app (scripts\testes\test_articlab.py).
REM Uso:  scripts\correr_testes.bat            -> todos os testes
REM       scripts\correr_testes.bat ui         -> so os testes com "ui" no nome
REM       scripts\correr_testes.bat -x         -> para no primeiro erro (aceita opcoes do pytest)
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
set QT_QPA_PLATFORM=offscreen
set QT_QPA_FONTDIR=C:\Windows\Fonts

if not exist ".venv\Scripts\python.exe" (
    echo Falta o ambiente .venv. Crie-o com:
    echo    python -m venv .venv
    echo    .venv\Scripts\pip install -r requirements.txt
    exit /b 1
)

set ARGS=%*
if "%~1"=="" goto todos
set PRIMEIRO=%~1
if not "%PRIMEIRO:~0,1%"=="-" set ARGS=-k %*

:todos
echo A correr os testes (scripts\testes\test_articlab.py)...
".venv\Scripts\python.exe" -m pytest -q %ARGS%
set RC=%ERRORLEVEL%
echo.
if %RC%==0 (echo Resultado: todos os testes passaram.) else (echo Resultado: ha testes a falhar ^(codigo %RC%^).)
if "%~1"=="" pause
exit /b %RC%
