@echo off
setlocal
cd /d "%~dp0\..\.."

echo [Portable Build] Instalando herramientas...
e:/Drymill_2.0/.venv/Scripts/python.exe -m pip install --upgrade pip
e:/Drymill_2.0/.venv/Scripts/python.exe -m pip install pyinstaller

echo [Portable Build] Limpiando build previo...
if exist "deployment\portable\build" rmdir /s /q "deployment\portable\build"
if exist "deployment\portable\dist" rmdir /s /q "deployment\portable\dist"
if exist "deployment\portable\_staging_frontend" rmdir /s /q "deployment\portable\_staging_frontend"

echo [Portable Build] Preparando frontend (excluyendo temporales Office)...
robocopy "app\frontend" "deployment\portable\_staging_frontend" /E /NFL /NDL /NJH /NJS /NC /NS /NP /XF "~$*" >nul
if errorlevel 8 (
  echo [Portable Build] ERROR al preparar staging de frontend.
  exit /b 1
)

echo [Portable Build] Compilando DryMillPortable.exe ...
e:/Drymill_2.0/.venv/Scripts/python.exe -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --name DryMillPortable ^
  --onedir ^
  --console ^
  --paths . ^
  --add-data "deployment/portable/_staging_frontend;app/frontend" ^
  --add-data "data;data" ^
  --add-data "config;config" ^
  --distpath "deployment/portable/dist" ^
  --workpath "deployment/portable/build" ^
  app/backend/main.py

if errorlevel 1 (
  echo [Portable Build] ERROR en compilacion.
  exit /b 1
)

if exist "deployment\portable\_staging_frontend" rmdir /s /q "deployment\portable\_staging_frontend"

echo [Portable Build] Copiando config y data locales al directorio portable...
xcopy "config" "deployment\portable\dist\DryMillPortable\config" /I /E /Y /Q >nul
xcopy "data" "deployment\portable\dist\DryMillPortable\data" /I /E /Y /Q >nul

echo [Portable Build] Generando lanzador...
(
  echo @echo off
  echo setlocal
  echo cd /d "%%~dp0"
  echo set "API_HOST=0.0.0.0"
  echo set "API_PORT=8000"
  echo net session ^>nul 2^>nul
  echo if %%errorlevel%%==0 ^(
  echo   netsh advfirewall firewall add rule name="DryMill Portable 8000" dir=in action=allow protocol=TCP localport=%%API_PORT%% ^>nul 2^>nul
  echo ^)
  echo for /f "tokens=*" %%%%I in ^('powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 ^| Where-Object { $_.IPAddress -notlike '127.*' -and $_.PrefixOrigin -ne 'WellKnown' } ^| Select-Object -First 1 -ExpandProperty IPAddress)"'^) do set "LAN_IP=%%%%I"
  echo if not defined LAN_IP set "LAN_IP=127.0.0.1"
  echo echo DryMill escuchando en: http://%%LAN_IP%%:%%API_PORT%%/
  echo start "DryMill Portable" cmd /k "set API_HOST=%%API_HOST%% ^& set API_PORT=%%API_PORT%% ^& DryMillPortable.exe"
  echo timeout /t 3 ^>nul
  echo start "" "http://%%LAN_IP%%:%%API_PORT%%/"
  echo endlocal
) > "deployment\portable\dist\DryMillPortable\iniciar_drymill_portable.bat"

(
  echo @echo off
  echo setlocal
  echo taskkill /IM DryMillPortable.exe /F ^>nul 2^>nul
  echo echo Proceso DryMillPortable detenido.
  echo endlocal
) > "deployment\portable\dist\DryMillPortable\detener_drymill_portable.bat"

echo [Portable Build] Creando ZIP portable...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; if (Get-Process DryMillPortable -ErrorAction SilentlyContinue) { Get-Process DryMillPortable | Stop-Process -Force }; Start-Sleep -Seconds 2; if (Test-Path 'deployment/portable/DryMillPortable_v0.zip') { Remove-Item 'deployment/portable/DryMillPortable_v0.zip' -Force }; Compress-Archive -Path 'deployment/portable/dist/DryMillPortable/*' -DestinationPath 'deployment/portable/DryMillPortable_v0.zip' -Force"

if errorlevel 1 (
  echo [Portable Build] Aviso: fallo al crear ZIP en primer intento. Reintentando...
  timeout /t 3 >nul
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; if (Test-Path 'deployment/portable/DryMillPortable_v0.zip') { Remove-Item 'deployment/portable/DryMillPortable_v0.zip' -Force }; Compress-Archive -Path 'deployment/portable/dist/DryMillPortable/*' -DestinationPath 'deployment/portable/DryMillPortable_v0.zip' -Force"
)

if not exist "deployment\portable\DryMillPortable_v0.zip" (
  echo [Portable Build] ERROR: no fue posible crear el ZIP portable.
  exit /b 1
)

echo [Portable Build] OK: deployment\portable\dist\DryMillPortable y deployment\portable\DryMillPortable_v0.zip
endlocal
