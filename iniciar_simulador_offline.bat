@echo off
setlocal

cd /d "%~dp0"

echo [SIM] Verificando entorno virtual...
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No se encuentra .venv\Scripts\python.exe
    pause
    exit /b 1
)

set API_HOST=0.0.0.0
set API_PORT=8000
set DRYMILL_URL=http://127.0.0.1:%API_PORT%

start "DryMill Backend Offline" cmd /k "cd /d ""%~dp0"" & set API_HOST=%API_HOST% & set API_PORT=%API_PORT% & .venv\Scripts\python.exe app\backend\main.py"

echo [SIM] Esperando backend...
timeout /t 4 >nul

echo [SIM] Iniciando simulador de linea...
start "DryMill Simulador Offline" cmd /k "cd /d ""%~dp0"" & .venv\Scripts\python.exe scripts\simulation\simulate_offline_line.py --base-url %DRYMILL_URL%"

echo [SIM] Iniciando simulador de PLC (Lug Counter)...
start "DryMill PLC Simulator Offline" cmd /k "cd /d ""%~dp0"" & .venv\Scripts\python.exe scripts\simulation\simulate_plc.py --push-url %DRYMILL_URL%/api/speed/lug-counter-snapshot"

echo [SIM] Abriendo navegador...
start "" "%DRYMILL_URL%"

echo [SIM] Listo. Se abrieron tres consolas: backend, simulador de linea y simulador de PLC.
echo [SIM] Para detenerlos, cierra las tres ventanas o presiona Ctrl+C en cada una.

endlocal