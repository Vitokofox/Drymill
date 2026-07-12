@echo off
setlocal

REM Obtener de forma dinamica la ruta del USB (donde reside este archivo batch)
set USB_DIR=%~dp0

echo ========================================================
echo  Iniciando Descarga de Datos TISA
echo  Los datos se guardaran directamente en la USB: %USB_DIR%
echo ========================================================

REM Cambiar al directorio de herramientas en el USB
cd /d "%USB_DIR%tools"

REM Verificar que el ejecutable existe
if not exist descargar_datos_tisa.exe (
    echo [ERROR] No se encuentra el archivo: %USB_DIR%tools\descargar_datos_tisa.exe
    echo Por favor asegurese de copiar la carpeta 'tools' completa a la USB.
    pause
    exit /b 1
)

REM Ejecutar el descargador indicando que guarde la salida directamente en la raiz de la USB
descargar_datos_tisa.exe --output "%USB_DIR%datos_tisa_exportados.csv"

echo.
echo ========================================================
echo  Descarga completada. El archivo se guardo en:
echo  %USB_DIR%datos_tisa_exportados.csv
echo ========================================================
pause
