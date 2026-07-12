# DryMill Portable SIN Python (v0)

Este paquete permite ejecutar DryMill sin instalar Python ni crear entorno virtual en el PC destino.

## Artefacto final
- `portable_v0/DryMillPortable_v0.zip`

## Contenido esperado del ZIP
- `DryMillPortable.exe`
- `iniciar_drymill_portable.bat`
- `detener_drymill_portable.bat`
- dependencias empaquetadas por PyInstaller

## Uso en PC de operaciones
1. Copiar y descomprimir `DryMillPortable_v0.zip` en una carpeta local (ej. `C:\DryMillPortable`).
2. Ejecutar `iniciar_drymill_portable.bat`.
3. Abrir en navegador:
- `http://127.0.0.1:8000/`
- `http://127.0.0.1:8000/corte_programa.html`

## Estabilidad operacional
- Se incluye modo de ventana sin línea activa `17:30-00:00`.
- En esa ventana el frontend baja frecuencia de refresco automáticamente para reducir carga y evitar conflictos.
