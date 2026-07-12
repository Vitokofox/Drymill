# Refactorización de DryMill 2.0

Este documento describe la arquitectura limpia implementada en DryMill 2.0 para separar el backend monolítico (`main.py`) en módulos especializados y agregar seguridad sin alterar los contratos de API ni la estructura JSON de los endpoints existentes.

---

## 1. Objetivos de la Refactorización

- **Modularidad y Separación de Responsabilidades**: Distribuir el backend en capas claras (`core`, `repositories`, `schemas`, `industrial`, `services`, `routers`).
- **Seguridad Robustecida**: Introducir validación opcional de API Key mediante el header `X-API-Key` y control estricto de CORS para redes locales y orígenes autorizados.
- **Mantenibilidad del Frontend**: Centralizar el consumo de la API, los gráficos y el WebSocket en módulos clientes reutilizables.
- **Garantía de Compatibilidad**: Preservar exactamente el enrutamiento de la API, códigos HTTP y payloads JSON para evitar fallos en clientes legacy.

---

## 2. Nueva Estructura del Proyecto (Backend)

La lógica del servidor se organizó bajo la carpeta `src/backend/` de la siguiente manera:

```text
src/backend/
├── main.py                     # Punto de entrada y configuración de FastAPI
├── data_engine.py              # Script legacy autónomo para descarga de reportes
├── core/                       # Configuraciones y adaptadores globales
│   ├── config.py               # Variables de entorno y rutas fijas
│   ├── logging.py              # Logging estructurado en formato JSON
│   ├── mongo.py                # Conectividad MongoDB y loop de recuperación (circuit breaker)
│   ├── sqlite.py               # Inicialización y conexiones de SQLite
│   ├── security.py             # Dependencias de seguridad (API Key) y CORS regex
│   └── stomp.py                # Cliente y bridge de mensajería STOMP
├── repositories/               # Capa de Acceso a Datos (DAO)
│   ├── json_config_repository.py  # Lecturas y escrituras de archivos de config JSON
│   ├── mongo_repository.py        # Consultas a MongoDB para producción
│   └── sqlite_repository.py       # Consultas e inserciones en base de datos SQLite
├── schemas/                    # Modelos de Validación (Pydantic)
│   ├── cascade_schemas.py
│   ├── config_schemas.py
│   ├── report_schemas.py
│   ├── shift_schemas.py
│   ├── simulation_schemas.py
│   └── speed_schemas.py
├── industrial/                 # Lógica Física de Sensores y Planta
│   ├── sensors.py              # Mapeo de marcas de sensores, largos y volumen
│   └── cascade.py              # Lógica de cascada y parada de línea
├── services/                   # Lógica de Negocio (Servicios)
│   ├── bin_service.py          # Estado en tiempo real y estadísticas de buzones
│   ├── kpi_service.py          # KPIs de turno, ritmo y factor operativo
│   ├── report_service.py       # Generación de reportes detallados y resumen
│   ├── shift_service.py        # Gestión de jornada, personal y presets
│   ├── speed_service.py        # Cálculo de velocidades en intervalos de tiempo
│   └── simulation_service.py   # Control de simulaciones fuera de línea
└── routers/                    # Endpoints de API expuestos (Controladores)
    ├── configuracion.py        # Parámetros, personal y presets del sistema
    ├── health.py               # Diagnóstico de servicios (Mongo, SQLite, STOMP)
    ├── turnos.py               # Datos del turno, archivado y reportes de parada
    ├── velocidad.py            # Series temporales de velocidad
    ├── reportes.py             # Resúmenes y exportaciones a Excel
    ├── buzones.py              # Buzones en tiempo real
    ├── simulacion.py           # Inyección de pulsos simulados
    └── websocket.py            # Canal WebSockets (/ws/live)
```

---

## 3. Implementación de Seguridad y CORS

### API Key
Se añadió el middleware de validación a través de la dependencia `verify_api_key` en `core/security.py`:
- Valida que las solicitudes entrantes incluyan la cabecera `X-API-Key`.
- Si la variable de entorno `API_KEY` está vacía, la autenticación se omite de forma transparente.
- El endpoint público `/api/config/client-api-key` provee la clave para ambientes locales/desarrollo **únicamente** si `ALLOW_CLIENT_KEY_ENDPOINT=true`. En producción, responde de inmediato con `403 Forbidden`.

### CORS (Cross-Origin Resource Sharing)
Para permitir integraciones seguras en entornos industriales locales, `setup_cors` valida orígenes dinámicamente mediante la expresión regular `allow_origin_regex` para admitir:
- `localhost` y `127.0.0.1` en cualquier puerto.
- Direcciones IP pertenecientes a subredes privadas locales: `192.168.x.x`, `10.x.x.x`, y `172.16.x.x` a `172.31.x.x`.
- Orígenes específicos configurados en la variable de entorno `ALLOWED_CORS_ORIGINS`.

---

## 4. Refactorización del Frontend (Etapa 1)

Se crearon cuatro módulos centralizados en la carpeta `src/frontend/` para agrupar funcionalidades comunes:
1. `api-client.js`: Orquesta las solicitudes API de `fetch`, inyectando la cabecera `X-API-Key` automáticamente y administrando el refresco de credenciales si el backend responde con `403`.
2. `websocket-client.js`: Maneja el ciclo de vida y reconexión automática del canal en tiempo real `/ws/live`.
3. `ui-state.js`: Mantiene el estado global reactivo de componentes como banners de modo degradado.
4. `chart-service.js`: Define el tema visual y la configuración para los gráficos de Chart.js.

### Páginas Migradas
- **`velocidad_turno.html`**: Consume la API usando `apiClient` e inicializa los gráficos mediante una interfaz limpia.
- **`indicadores_en_linea.html`**: Migró todos los consumos a endpoints a través del cliente unificado.
- **`live_buzones.html`**: Utiliza el listener de `wsClient` y maneja las consultas optimizadas con `apiClient`.

---

## 5. Pruebas y Verificación

Se implementó una suite completa de pruebas unitarias y de integración bajo la carpeta `tests/`.

### Ejecución de Pruebas
Para correr las pruebas de compatibilidad y regresión del backend, ejecute:
```powershell
.venv\Scripts\python -m unittest discover -s tests -p "test_*.py"
```

Las pruebas validan de manera automática:
1. **Health Checks**: Respuesta esperada de `/api/health`.
2. **Cálculo de Buckets**: Agrupación matemática correcta de velocidades en intervalos.
3. **Seguridad de API Key**: Respuestas correctas (403 vs 200) según la presencia o ausencia de cabeceras de autorización.
4. **Endpoint de API Key del Cliente**: Bloqueo estricto del endpoint en simulación de producción.
