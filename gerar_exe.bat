@echo off
title LiveGrab - Gerando .exe

echo.
echo  === LiveGrab - Gerando .exe ===
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERRO] Python nao encontrado!
    echo Instale em: https://www.python.org/downloads/
    echo Marque "Add Python to PATH" na instalacao.
    pause
    exit /b 1
)

echo [1/3] Instalando dependencias...
pip install yt-dlp customtkinter pillow pyinstaller --upgrade --quiet

echo [2/3] Compilando (pode demorar alguns minutos)...
rem  --add-data leva a pasta assets para dentro do .exe: e de la que o
rem  programa le o icone em tempo de execucao (ver resource_path).
rem  O --icon e outra coisa: define o icone do proprio arquivo .exe.
rem  --collect-all customtkinter e obrigatorio porque o tema vem em
rem  arquivos .json que o PyInstaller nao enxerga sozinho.
python -m PyInstaller --onedir --windowed --name "LiveGrab" ^
  --icon "%~dp0assets\icon.ico" ^
  --add-data "%~dp0assets;assets" ^
  --collect-all customtkinter ^
  --hidden-import yt_dlp --collect-all yt_dlp ^
  "%~dp0livegrab.py"

if errorlevel 1 (
    echo [ERRO] Falha na compilacao.
    pause
    exit /b 1
)

echo [3/3] Organizando arquivos...
if exist "%~dp0LiveGrab" rmdir /s /q "%~dp0LiveGrab"
xcopy /e /i /y "%~dp0dist\LiveGrab" "%~dp0LiveGrab" >nul 2>&1
rmdir /s /q "%~dp0dist" >nul 2>&1
rmdir /s /q "%~dp0build" >nul 2>&1
del /q "%~dp0LiveGrab.spec" >nul 2>&1

echo.
echo  === Pronto! ===
echo.
echo  Abra a pasta "LiveGrab" e clique no LiveGrab.exe dentro dela.
echo  Para usar em outro PC, copie a pasta inteira.
echo.
echo  OBS: para audio e para baixar trecho, instale o ffmpeg:
echo  winget install ffmpeg
echo.
pause
