@echo off
chcp 65001 >nul
title Conectar o Claude Code
rem Conecta o Claude Code (usado pelo Merlin) a sua conta do Claude. Rode uma vez.
set "CLAUDE_EXE="
for /f "delims=" %%i in ('where claude 2^>nul') do if not defined CLAUDE_EXE set "CLAUDE_EXE=%%i"
if not defined CLAUDE_EXE (
    for /f "delims=" %%i in ('dir /b /s /o-d "%LOCALAPPDATA%\Claude-Data\claude.exe" "%APPDATA%\Claude\claude-code\claude.exe" 2^>nul') do if not defined CLAUDE_EXE set "CLAUDE_EXE=%%i"
)
if not defined CLAUDE_EXE (
    echo Nao achei o Claude Code. Instale o app Claude ou o Claude Code: https://claude.com/download
    pause
    exit /b 1
)
echo Usando: %CLAUDE_EXE%
"%CLAUDE_EXE%" auth login
"%CLAUDE_EXE%" auth status
pause
