# DryMill 2.0 - Sistema de Analítica Industrial

Proyecto de analítica y reporte para el sistema de aserradero Tisa. Esta versión 2.0 se enfoca en el acceso directo a datos, procesamiento eficiente y una interfaz premium.

## Estructura del Proyecto

- `src/`: Código fuente principal.
    - `backend/`: Lógica de extracción de datos (`data_engine.py`) y conexión a MongoDB.
    - `frontend/`: Archivos de diseño y componentes UI (`index.css`).
- `data/`: Almacenamiento local.
    - `offline_data/`: Respaldos JSON de metadatos (Productos, Sorts, Configuración de sensores) para desarrollo sin conexión.
    - `reports/`: Historial de reportes Excel generados.
- `scripts/`: Utilidades y diagnóstico.
    - `debug/`: Scripts de prueba y análisis de arquitectura.

## Colores Corporativos (RGB)
- **Gris Tierra**: `#696158`
- **Dorado**: `#BFB800`
- **Naranja**: `#EA7600`
- **Beige**: `#DFD1A7`

## Ejecución
Los scripts principales se encuentran en `src/backend/` y `scripts/`. Utilice el entorno virtual `.venv` para asegurar las dependencias.

## Variables de Entorno Recomendadas
- `TISA_HOST`: Host de MongoDB de Tisa (default: `192.168.22.10`).
- `MONGO_PORT`: Puerto de MongoDB (default: `27017`).
- `MONGO_TIMEOUT_MS`: Timeout de conexión/selección de servidor en ms (default: `2000`).
- `MONGO_SOCKET_TIMEOUT_MS`: Timeout de socket MongoDB en ms (default: `5000`).
- `POLL_INTERVAL_SECONDS`: Intervalo del poller realtime en segundos (default: `1.0`).
- `API_HOST`: Host de arranque de FastAPI/Uvicorn (default: `0.0.0.0`).
- `API_PORT`: Puerto de arranque de FastAPI/Uvicorn (default: `8000`).
