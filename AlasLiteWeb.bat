@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>nul

set "_root=%~dp0"
if "%_root:~-1%"=="\" set "_root=%_root:~0,-1%"
cd /d "%_root%"
title ALAS Lite (Web Server)

set "PATH=%_root%\toolkit;%_root%\toolkit\alias;%_root%\toolkit\command;%_root%\toolkit\Git\mingw64\bin;%_root%\.venv\Scripts;%PATH%"

set "_py="
if exist "%_root%\toolkit\python.exe" set "_py=%_root%\toolkit\python.exe"
if not defined _py if exist "%_root%\runtime\python\python.exe" set "_py=%_root%\runtime\python\python.exe"
if not defined _py if exist "%_root%\.venv\Scripts\python.exe" set "_py=%_root%\.venv\Scripts\python.exe"
if not defined _py (
  for /f "delims=" %%P in ('where python 2^>nul') do (
    echo "%%P" | findstr /i "WindowsApps" >nul
    if errorlevel 1 if not defined _py set "_py=%%P"
  )
)

if not defined _py (
  echo [ALAS-Lite] Python not found.
  pause
  exit /b 1
)

"%_py%" -m backend.launch_lite --open-browser %*
if errorlevel 1 pause
