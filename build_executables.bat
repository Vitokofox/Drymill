@echo off
echo ========================================================
echo  Compilando Ejecutables de Drymill 2.0 con PyInstaller
echo ========================================================

REM Verificar si PyInstaller esta instalado
pyinstaller --version >nul 2>&1
IF %ERRORLEVEL% NEQ 0 (
    echo PyInstaller no esta instalado o no esta en el PATH.
    echo Ejecutando: pip install pyinstaller
    pip install pyinstaller
)

echo.
echo Compilando DrymillSetup.exe...
pyinstaller --onefile --name DrymillSetup tools\drymill_setup.py

echo.
echo Compilando DrymillLauncher.exe...
pyinstaller --onefile --name DrymillLauncher tools\drymill_launcher.py

echo.
echo ========================================================
echo  Compilacion finalizada.
echo  Los ejecutables se encuentran en la carpeta "dist\".
echo  Por favor, mueva DrymillSetup.exe y DrymillLauncher.exe 
echo  a la carpeta raiz del proyecto (e:\Drymill_2.0) antes de ejecutarlos.
echo ========================================================
pause
