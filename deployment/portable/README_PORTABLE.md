# DryMill Portable v0 (Operaciones)

## Objetivo
Esta version permite ejecutar DryMill en el PC de operaciones para familiarizacion inicial de operadores.

## Inicio rapido
1. Copiar la carpeta completa del proyecto al PC destino.
2. Ejecutar `portable_v0\\iniciar_portable_operaciones.bat`.
3. Abrir en navegador: `http://127.0.0.1:8000/`.

## Modulos clave
- Inicio: `/`
- Buzones en linea: `/live_buzones.html`
- Corte de programa (nuevo): `/corte_programa.html`

## Estabilidad operacional aplicada
- Se agrego modo estable en ventana sin linea activa `17:30-00:00`.
- En esa ventana se reduce automaticamente la frecuencia de refresco para evitar carga innecesaria y posibles conflictos.

## Cierre
- Ejecutar `portable_v0\\detener_backend.bat` para detener backend.

## Nota
Esta es una version v0 de adopcion operativa. No reemplaza aun un despliegue productivo formal (servicio Windows, logs centralizados, monitoreo y backup).
