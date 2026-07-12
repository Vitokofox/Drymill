@echo off
echo ========================================================
echo  Compilando Descargador de Datos TISA Standalone
echo ========================================================

REM Verificar PyInstaller
pyinstaller --version >nul 2>&1
if %errorlevel% neq 0 (
    echo PyInstaller no esta instalado. Instalando...
    pip install pyinstaller
)

REM Ejecutar PyInstaller para compilar el script
pyinstaller --onefile --console --name descargar_datos_tisa scripts\descargar_datos_tisa.py

echo ========================================================
echo  Compilacion terminada.
echo  El ejecutable se encuentra en: dist\descargar_datos_tisa.exe
echo ========================================================
pause
