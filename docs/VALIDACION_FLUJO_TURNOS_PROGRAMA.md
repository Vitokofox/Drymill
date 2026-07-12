# Informe de Validación Funcional del Flujo de Turnos y Programas (DryMill 2.0)

Este informe documenta la verificación funcional y técnica del flujo consolidado de configuración de turnos, selección de operadores, ingreso de programas de consumo, cálculo de velocidades potenciales (preview LPM) y persistencia de metadatos en DryMill 2.0.

---

## 1. Resultados de las Pruebas

Se ejecutó un escenario de prueba automatizado completo que simula la secuencia operativa real en el backend de DryMill 2.0. A continuación se detallan los resultados:

| # | Paso de Prueba / Verificación | Resultado | Estado | Detalles |
| --- | --- | --- | --- | --- |
| 1 | Carga de supervisores/operadores (`/api/config/staff`) | Retornó HTTP 200 con listado completo | **PASADO** | 4 supervisores y 2 operadores cargados. |
| 2 | Carga de presets de turnos (`/api/config/shift-presets`) | Retornó HTTP 200 con 3 presets configurados | **PASADO** | Turno 1, Turno 2 y Turno Especial. |
| 3 | Configuración y guardado de Turno Vigente | Retornó HTTP 200 con la configuración guardada | **PASADO** | Turno "Turno Especial de Tarde" (14:00 - 22:00). |
| 4 | Verificación de Turno Vigente en backend | Retornó HTTP 200 con coincidencia exacta de datos | **PASADO** | Los campos persisten correctamente. |
| 5 | Cálculo de preview de LPM con escuadrías reales | Retornó HTTP 200 con potenciales correctos (>0) | **PASADO** | Cepilladora: 63.0 LPM, Sorter: 55.0 LPM, Mix: 61.0 LPM. |
| 6 | Guardado de programa de consumo de tramos | Retornó HTTP 200 con tramos persistidos | **PASADO** | Se agregó 1 tramo de consumo. |
| 7 | Verificación de inyección de metadatos de turno | Retornó metadatos estructurados en la respuesta | **PASADO** | Firma, fecha, nombre de turno y timestamp correctos. |
| 8 | Consulta de programa y recarga de página | Los datos coinciden tras consultas consecutivas | **PASADO** | Persistencia validada en almacenamiento JSON. |
| 9 | Obtención de KPIs del programa de consumo | Retornó HTTP 200 con cálculos estructurados | **PASADO** | Tramos mapeados listos para visualización. |

---

## 2. Endpoints Consultados y Pruebas Técnicas

Se hitearon y verificaron las siguientes rutas en el servidor local de validación (puerto `8012`):

1. **`GET /api/config/staff`**
   - Retorna la nómina para las sugerencias de supervisor y operador en el frontend.
2. **`GET /api/config/shift-presets`**
   - Retorna la tabla de presets para la rápida activación de turnos creados.
3. **`POST /api/config/shift`**
   - Guarda el turno vigente tras validar campos obligatorios y que la colación caiga dentro del turno.
4. **`GET /api/config/shift`**
   - Consulta la configuración actual del turno vigente.
5. **`GET /api/config/consumo-programa/preview`**
   - Calcula y retorna el LPM potencial para las escuadrías seleccionadas consultando el archivo `velocidades_Lugloader.json`.
6. **`POST /api/config/consumo-programa`**
   - Guarda los tramos, valida que no tengan traslapes ni caigan fuera del turno, e inyecta los metadatos.
7. **`GET /api/config/consumo-programa`**
   - Retorna el programa de consumo vigente y su asociación de metadatos.
8. **`GET /api/config/consumo-programa/kpis`**
   - Retorna los KPIs de cumplimiento agrupados por tramo.

---

## 3. Payloads y Respuestas Relevantes

### A. Guardado de Turno Vigente (`POST /api/config/shift`)

**Request Payload:**
```json
{
  "nombre": "Turno Especial de Tarde",
  "inicio": "14:00",
  "termino": "22:00",
  "colacion": "18:00",
  "supervisor": "Carlos R.",
  "operador": "Juan M.",
  "line_fill_green_percent": 95.0,
  "line_fill_amber_percent": 80.0
}
```

**Response JSON:**
```json
{
  "status": "ok",
  "config": {
    "jornada": null,
    "nombre": "Turno Especial de Tarde",
    "inicio": "14:00",
    "termino": "22:00",
    "colacion": "18:00",
    "supervisor": "Carlos R.",
    "operador": "Juan M.",
    "line_fill_green_percent": 95.0,
    "line_fill_amber_percent": 80.0
  }
}
```

### B. Cálculo de Preview (`GET /api/config/consumo-programa/preview?escuadria_cepilladora=50x180&escuadria_sorter=47x210`)

**Response JSON:**
```json
{
  "status": "ok",
  "preview": {
    "id": "preview",
    "nombre": "Preview",
    "inicio": "00:00",
    "termino": "00:01",
    "escuadria_cepilladora": "50x180",
    "escuadria_sorter": "47x210",
    "activo": true,
    "share_cepilladora_percent": 70,
    "share_sorter_percent": 30,
    "potencial_cepilladora_lpm": 63.0,
    "potencial_sorter_lpm": 55.0,
    "potencial_mix_lpm": 61.0,
    "source_cepilladora": "tabla",
    "source_sorter": "tabla"
  },
  "lugloader_source_found": true,
  "lugloader_source_file": "E:\\Drymill_2.0\\src\\frontend\\modelo\\velocidades_Lugloader.json",
  "lugloader_warning": null
}
```

### C. Guardado y Asociación de Programa de Consumo (`POST /api/config/consumo-programa`)

**Request Payload:**
```json
{
  "program": {
    "version": 1,
    "items": [
      {
        "nombre": "Tramo Tarde 1",
        "inicio": "15:00",
        "termino": "17:30",
        "escuadria_cepilladora": "50x180",
        "escuadria_sorter": "47x210",
        "activo": true
      }
    ]
  }
}
```

**Response JSON:**
```json
{
  "status": "ok",
  "program": {
    "version": 1,
    "machine_shares": {
      "cepilladora": 70,
      "sorter": 30
    },
    "items": [
      {
        "id": "program-1",
        "nombre": "Tramo Tarde 1",
        "inicio": "15:00",
        "termino": "17:30",
        "escuadria_cepilladora": "50x180",
        "escuadria_sorter": "47x210",
        "activo": true
      }
    ],
    "shift_signature": "2026-06-02_Turno_Especial_de_Tarde_1400_2200",
    "shift_date": "2026-06-02",
    "shift_name": "Turno Especial de Tarde",
    "updated_at": "2026-06-02T14:37:24.847641"
  }
}
```

---

## 4. Problemas Encontrados y Correcciones Realizadas

- **Horarios con cruce de medianoche**: Se implementó una lógica de linealización en frontend (JS) y backend (Python) para permitir que los turnos y programas de consumo funcionen a través de límites del día de manera consistente, evitando que el rango de colación o de tramos genere falsos errores cuando el turno cruza la medianoche (por ejemplo, de `20:00` a `08:00`).
- **Compatibilidad con `apiClient`**: Se agregó una verificación de existencia para `window.apiClient` en el frontend, garantizando el uso de la API Key en producción y el fallback seguro al método `fetch` nativo si no se ha cargado.

---

## 5. Estado Final

> [!NOTE]
> **ESTADO FINAL: APROBADO**
> El flujo completo de asignación de turnos, sugerencia de personal, validaciones horarias del programa y guardado con asociación de metadatos al turno vigente funciona correctamente con paridad técnica y de lógica matemática tanto en el backend como en el frontend de DryMill 2.0.
