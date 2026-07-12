@echo off
setlocal enabledelayedexpansion

:: ==========================================
:: Drymill 2.0 - Startup Script
:: ==========================================

echo [SYSTEM] Localizando entorno virtual...
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No se encuentra el entorno virtual en .venv\Scripts\python.exe
    echo [INFO] Por favor, crea el entorno virtual antes de continuar.
    pause
    exit /b
)

set API_HOST=0.0.0.0
set API_PORT=8010
set PLC_IP=192.168.2.10
set DRYMILL_URL=http://127.0.0.1:%API_PORT%/v2/
set DRYMILL_V1_URL=http://127.0.0.1:%API_PORT%/

echo [SYSTEM] Iniciando Backend en http://127.0.0.1:%API_PORT%...
echo [SYSTEM] Iniciando Monitor de PLC en ventana aparte...
start "DryMill PLC Monitor" cmd /k "cd /d ""%~dp0"" & .venv\Scripts\python.exe scripts\plc\watch_plc_speed_lug.py --ip %PLC_IP% --push-url http://127.0.0.1:%API_PORT%/api/speed/lug-counter-snapshot"

echo [SYSTEM] Abriendo Frontend V2 en %DRYMILL_URL%...
echo [SYSTEM] Frontend V1 disponible en %DRYMILL_V1_URL%
echo [SYSTEM] Acceso desde otros PCs: http://IP_DE_ESTE_PC:%API_PORT%/v2/

:: Abrir navegador en el nuevo Frontend V2
start "" "%DRYMILL_URL%"

:: Ejecutar el servidor uvicorn
".venv\Scripts\python.exe" "app\backend\main.py"

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] El servidor se detuvo inesperadamente.
    pause
)
