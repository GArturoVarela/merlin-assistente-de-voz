@echo off
chcp 65001 >nul
title Instalador do Merlin
cd /d "%~dp0"
echo.
echo  ===== Instalador do Merlin =====
echo.

rem 1. Python 3.12
py -3.12 --version >nul 2>&1
if errorlevel 1 (
    echo  [X] Python 3.12 nao encontrado.
    echo      Instale pelo site https://www.python.org/downloads/release/python-3120/
    echo      ou rode no terminal:  winget install Python.Python.3.12
    echo      Depois rode este instalador de novo.
    pause
    exit /b 1
)
echo  [OK] Python 3.12 encontrado.

rem 2. Ambiente Python e bibliotecas
if not exist ".venv\Scripts\python.exe" (
    echo  Criando o ambiente Python...
    py -3.12 -m venv .venv || goto erro
)
echo  Instalando as bibliotecas (pode levar alguns minutos)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro

where nvidia-smi >nul 2>&1
if not errorlevel 1 (
    echo  Placa NVIDIA encontrada: instalando as bibliotecas CUDA (cerca de 1 GB)...
    ".venv\Scripts\python.exe" -m pip install -r requirements-nvidia.txt || goto erro
) else (
    echo  Sem placa NVIDIA: o Whisper vai rodar no processador.
)

rem 3. Voz e modelos
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" baixar_modelos.py || goto erro

rem 4. Atalho na area de trabalho
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Merlin.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='\"%~dp0merlin.py\"'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0merlin_m.ico,0'; $s.Description='Merlin, assistente de voz'; $s.Save()"
echo  [OK] Atalho "Merlin" criado na area de trabalho.

rem 5. Claude Code
echo.
where claude >nul 2>&1
if errorlevel 1 (
    if not exist "%LOCALAPPDATA%\Claude-Data" if not exist "%APPDATA%\Claude\claude-code" (
        echo  [!] Nao achei o Claude Code. Sem ele, o Merlin so faz os comandos simples.
        echo      Instale o app Claude para Windows ou o Claude Code: https://claude.com/download
    )
)
echo  Falta so conectar o Claude Code a sua conta do Claude (precisa de plano pago):
echo  rode o arquivo entrar-no-claude.bat uma vez.
echo.
echo  ===== Instalacao concluida. Abra o Merlin pelo atalho da area de trabalho. =====
pause
exit /b 0

:erro
echo.
echo  [X] Algo deu errado. Leia a mensagem acima e tente de novo.
pause
exit /b 1
