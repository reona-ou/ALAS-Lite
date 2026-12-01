@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>nul

set "_root=%~dp0"
if "%_root:~-1%"=="\" set "_root=%_root:~0,-1%"
cd /d "%_root%"
title ALAS Lite

set "PATH=%_root%\toolkit;%_root%\toolkit\alias;%_root%\toolkit\command;%_root%\toolkit\Git\mingw64\bin;%_root%\.venv\Scripts;%PATH%"

set "_py="
if exist "%_root%\toolkit\python.exe" set "_py=%_root%\toolkit\python.exe"
if not defined _py if exist "%_root%\.venv\Scripts\python.exe" set "_py=%_root%\.venv\Scripts\python.exe"
if not defined _py (
  for /f "delims=" %%P in ('where python 2^>nul') do (
    echo "%%P" | findstr /i "WindowsApps" >nul
    if errorlevel 1 if not defined _py set "_py=%%P"
  )
)
if not defined _py if exist "%USERPROFILE%\miniconda3\python.exe" set "_py=%USERPROFILE%\miniconda3\python.exe"
if not defined _py if exist "%USERPROFILE%\anaconda3\python.exe" set "_py=%USERPROFILE%\anaconda3\python.exe"

if not defined _py (
  echo [ALAS-Lite] Python not found. Put portable toolkit\python.exe here or add Python/Conda to PATH.
  pause
  exit /b 1
)

"%_py%" -m backend.portable_setup --check-only
if errorlevel 3 (
  echo [ALAS-Lite] Installing required lightweight desktop runtime dependencies...
  "%_py%" -m backend.portable_setup --install-deps
  if errorlevel 1 (
    pause
    exit /b 1
  )
) else if errorlevel 1 (
  pause
  exit /b 1
)

for %%I in ("%_py%") do set "_pyDir=%%~dpI"
set "_pyw=%_pyDir%pythonw.exe"
if exist "%_pyw%" (
  start "ALAS Lite" "%_pyw%" -m backend.desktop_app %*
) else (
  "%_py%" -m backend.desktop_app %*
  if errorlevel 1 pause
)
