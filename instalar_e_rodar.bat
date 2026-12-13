@echo off
chcp 65001 >nul
title LiveGrab - Instalação

echo.
echo  ================================================
echo    LiveGrab  -  Configuração inicial
echo  ================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo  [ERRO] Python não encontrado!
    echo.
    echo  Instale em: https://www.python.org/downloads/
    echo  Marque "Add Python to PATH" durante a instalação.
    echo.
    pause
    exit /b 1
)

echo  [1/2] Instalando dependências...
pip install yt-dlp customtkinter pillow --upgrade --quiet

echo  [2/2] Verificando ffmpeg...
ffmpeg -version >nul 2>&1
if errorlevel 1 (
    echo.
    echo  [AVISO] ffmpeg não encontrado.
    echo  Download de VIDEO funcionara normalmente.
    echo  Para audio e para baixar trecho, instale o ffmpeg:
    echo    winget install ffmpeg
    echo    ou acesse: https://ffmpeg.org/download.html
    echo.
    timeout /t 4 >nul
)

echo.
echo  Abrindo o LiveGrab...
python "%~dp0livegrab.py"
