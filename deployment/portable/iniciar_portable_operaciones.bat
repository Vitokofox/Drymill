@echo off
setlocal
cd /d "%~dp0\..\.."

echo [DryMill Portable v0] Preparando entorno...
if not exist ".venv\Scripts\python.exe" (
  echo Creando entorno virtual...
  python -m venv .venv
)

call .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r deployment\portable\requirements_portable.txt

echo Iniciando backend en http://127.0.0.1:8000 ...
start "DryMill Backend" cmd /k "cd /d %cd% && call .venv\Scripts\activate && python -m uvicorn app.backend.main:app --host 0.0.0.0 --port 8000"

timeout /t 3 >nul
start "DryMill" http://127.0.0.1:8000/

echo Listo. Usa deployment\portable\detener_backend.bat para cerrar el backend.
endlocal
