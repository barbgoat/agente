@echo off
REM Corre a bateria de testes da app (scripts\testes\test_articlab.py).
REM Uso:  scripts\correr_testes.bat                    -> todos os testes
REM       scripts\correr_testes.bat regras             -> um grupo (regras, pesquisa, interface, dados)
REM       scripts\correr_testes.bat interface escrita  -> grupos e areas juntos (area = test_<area>__ no nome)
REM       scripts\correr_testes.bat parte_do_nome      -> os testes com esse texto no nome
REM       scripts\correr_testes.bat -x                 -> opcoes do pytest (ex: -x para no primeiro erro)
REM Cada area esta num so grupo (o teste test_dependencias__cada_area_num_so_grupo confirma).
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0.."
set QT_QPA_PLATFORM=offscreen
set QT_QPA_FONTDIR=C:\Windows\Fonts

REM ---- grupos: as areas de cada um (o nome de cada teste comeca por test_<area>__)
set "G_REGRAS=caracteristicas regras texto fase2_comparacao referencia_certa codigos tipos escrita fichas paginas confirmacao fontes_pode_servir regras_ficheiro leituras resultado"
set "G_PESQUISA=fase1_pesquisa exa catalogo_fontes robustez local_confirmado opcoes niveis motor_falha motor_pausa avisos_motor teste_ligacao servicos avaliacao"
set "G_INTERFACE=ui janela tabela conversa pesquisa_guiada questionario instancia_unica"
set "G_DADOS=copias fase3_validacao_bd fase4_orcamento_emails fase5_fotos fase6_sync logs uso arquitetura dependencias"

if not exist ".venv\Scripts\python.exe" (
    echo Falta o ambiente .venv. Crie-o com:
    echo    python -m venv .venv
    echo    .venv\Scripts\pip install -r requirements.txt
    exit /b 1
)

set "TODAS= %G_REGRAS% %G_PESQUISA% %G_INTERFACE% %G_DADOS% "
set "K="
set "OPCOES="
set "NOMES="
for %%A in (%*) do (
    set "ARG=%%~A"
    if "!ARG:~0,1!"=="-" (
        set "OPCOES=!OPCOES! %%A"
    ) else (
        set "NOMES=!NOMES! %%~A"
        set "LISTA="
        if /i "%%~A"=="regras" set "LISTA=!G_REGRAS!"
        if /i "%%~A"=="pesquisa" set "LISTA=!G_PESQUISA!"
        if /i "%%~A"=="interface" set "LISTA=!G_INTERFACE!"
        if /i "%%~A"=="dados" set "LISTA=!G_DADOS!"
        REM uma area: test_<area>__; outro texto (parte do nome de um teste): tal como esta
        if not defined LISTA if not "!TODAS: %%~A =!"=="!TODAS!" set "LISTA=%%~A"
        if defined LISTA (
            for %%W in (!LISTA!) do (
                if defined K (set "K=!K! or test_%%W__") else (set "K=test_%%W__")
            )
        ) else (
            if defined K (set "K=!K! or %%~A") else (set "K=%%~A")
        )
    )
)

if defined K (
    echo A correr:!NOMES!
    ".venv\Scripts\python.exe" -m pytest -q --tb=line -rf -k "!K!" !OPCOES!
) else (
    echo A correr todos os testes...
    ".venv\Scripts\python.exe" -m pytest -q --tb=line -rf !OPCOES!
)
set RC=%ERRORLEVEL%
echo.
if %RC%==0 (echo Resultado: todos os testes passaram.) else (echo Resultado: ha testes a falhar ^(codigo %RC%^).)
if "%~1"=="" pause
exit /b %RC%
