@echo off
setlocal
for /f "tokens=2" %%P in ('tasklist /fi "imagename eq python.exe" /fo table /nh') do (
  taskkill /PID %%P /F >nul 2>nul
)
echo Backend Python detenido.
endlocal
