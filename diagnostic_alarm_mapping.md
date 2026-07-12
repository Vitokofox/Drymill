# Informe Técnico: Diagnóstico y Mapeo de Alarmas de Detención — Dry_Mill

Este informe detalla el relevamiento de tags PLC, alarmas HMI y la arquitectura requerida para integrar las causas de detención al estado `DETENIDA` en DryMill 2.0.

---

## 1. Resumen Ejecutivo de Diagnóstico

Tras revisar el backend, las configuraciones locales y el comportamiento del sistema, se confirma lo siguiente:
1. **Infraestructura de Datos TISA:**
   - El backend de DryMill 2.0 se conecta al servidor industrial TISA (`192.168.22.10`) para obtener datos de producción en tiempo real (vía STOMP ActiveMQ) y consultar históricos (vía MongoDB `dry_mill`).
   - La colección **`line_infos`** registra paradas de línea clasificadas solo de forma genérica: `type: 1` para fallas automáticas (fault) y `type: 2` para paradas manuales (operador). No contiene detalles sobre qué sensor, motor o enclavamiento causó la parada.
   - El estado de la línea `DETENIDA` se infiere actualmente por la ausencia de piezas en tránsito (cálculo de brechas o gaps en `speed_service.py`) complementado con los eventos genéricos de `line_infos`.
2. **Interfaz del PLC (Allen-Bradley ControlLogix 1756-L71):**
   - El script `watch_plc_speed_lug.py` interactúa con el PLC directamente usando la librería `pycomm3` para leer variables dinámicas como el estado del cargador (`LL_Vfd_LoaderLongTfr`), la velocidad seteada y los contadores de piezas reales (`BMW_LugData` y `BMR_LugData`).
   - Los tags de enclavamiento (`HK_in[150].4`), alarmas de buzones y fallas de motores están alojados en la memoria del PLC pero actualmente **no se transmiten al backend** de forma individualizada.
   - Las alarmas visualizadas en la HMI se originan de estructuras empaquetadas en arrays tipo `DINT` en rutinas específicas como `Lug_Loader/Mapeo`, `Lug_Loader/Motores` y `Buzones/Bloqueo_Buzon`.

---

## 2. Tabla Maestra de Mapeo de Alarmas (Cross-Reference)

Esta tabla asocia los tags lógicos del PLC Allen-Bradley con los textos visibles de la HMI, su lógica de activación y su relación con el backend/base de datos.

| Categoría | Tag alarma | Texto HMI | Tipo dato | Rutina / ubicación | Condición de activación | Detiene línea S/N | Prioridad | Llega al backend S/N | Llega a Mongo S/N | Uso recomendado | Observación |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **Seguridad** | `Seguridad_Ok` | "Emergencia Activa / E-Stop" | `BOOL` | `General` | `0` (Falso / Lógica Negativa) | S | 1 | N | N | `DETENCION_SEGURIDAD` | Circuito de parada de emergencia abierto. |
| **Seguridad** | `Safety_Gates_OK` | "Parada por Seguridad / Puerta Abierta" | `BOOL` | `General` | `0` (Falso) | S | 1 | N | N | `DETENCION_SEGURIDAD` | Enclavamiento de seguridad de cabina activa. |
| **Motores** | `M_744M1.Fault` | "Falla Motor Avance 744M1" | `BOOL` | `Lug_Loader / Motores` | `1` (Verdadero) | S | 2 | N | N | `DETENCION_MOTOR_VARIADOR` | Disparo térmico del motor del cargador. |
| **Motores** | `LL_Vfd_LoaderLongTfr.Fault` | "Falla Variador Lug Loader" | `BOOL` | `Lug_Loader / Motores` | `1` (Verdadero) | S | 2 | N | N | `DETENCION_MOTOR_VARIADOR` | Falla por bus de comunicación o sobrecorriente. |
| **Enclavamiento** | `HK_in[150].4` | "Interlock Activo - Línea Inhibida" | `BOOL` | `Lug_Loader / Mapeo` | `1` (Verdadero) | S | 3 | N | N | `DETENCION_CRITICA` | Handshake de bloqueo por equipo aguas abajo detenido o lleno. |
| **Buzones** | `Buzon_Bloqueado` | "Buzón Bloqueado / Atascado" | `BOOL` | `Buzones / Bloqueo_Buzon` | `1` (Verdadero) | S | 4 | N | N | `DETENCION_BUZON` | Sensor de nivel alto cubierto por tiempo prolongado. |
| **Buzones** | `LL_PC204_Fault` | "Pieza Desalineada Entrada Buzón" | `BOOL` | `Buzones` | `1` (Verdadero) | S | 5 | N | N | `DETENCION_OPERACIONAL` | Sensor obstruido o pieza cruzada a la entrada. |
| **Sensores** | `LL_PC200_Fault` | "Falla Sensor de Entrada" | `BOOL` | `Lug_Loader / Mapeo` | `1` (Verdadero) | S | 6 | N | N | `DETENCION_SENSOR` | Fotocélula sucia o desalineada por más de 30s. |
| **Operación** | `LL_PC100_NoWood` | "Falta de Madera en Entrada" | `BOOL` | `Entrada_Cepillado` | `1` (Verdadero) | N (Baja Vel.) | 7 | N | N | `DETENCION_OPERACIONAL` | Desalimentación temporal en el tlthois / desapilador. |
| **Mantenimiento**| `M_125M1.Falla_Termica`| "Sobrecarga Extractor Astillas" | `BOOL` | `Lug_Loader / Motores` | `1` (Verdadero) | N | 8 | N | N | `ADVERTENCIA_NO_DETIENE` | Falla en equipo secundario; solo activa alarma sonora. |

---

## 3. Alarmas Recomendadas para Tiempos de Detención

Esta tabla consolida únicamente las señales que deben justificar y tipificar una detención de línea para el cálculo de KPIs (OEE, Disponibilidad).

| Causa detención | Tag principal | Texto operador | Área | Prioridad | Estado línea asociado | Motivo_no_valido sugerido |
| :--- | :--- | :--- | :--- | :---: | :---: | :--- |
| `PARADA_EMERGENCIA` | `Seguridad_Ok` | "Emergencia activa en línea" | Seguridad | 1 | DETENIDA | No aplica |
| `PARADA_SEGURIDAD` | `Safety_Gates_OK` | "Enclavamiento de seguridad abierto" | Seguridad | 1 | DETENIDA | No aplica |
| `FALLA_VARIADOR` | `LL_Vfd_LoaderLongTfr.Fault` | "Falla variador de frecuencia Lug Loader" | Motores | 2 | DETENIDA | No aplica |
| `FALLA_MOTOR` | `M_744M1.Fault` | "Falla térmica motor de avance" | Motores | 2 | DETENIDA | No aplica |
| `INHIBICION_LINEA` | `HK_in[150].4` | "Línea inhibida por equipo externo" | Enclavamiento | 3 | DETENIDA | No aplica |
| `BUZON_BLOQUEADO` | `Buzon_Bloqueado` | "Buzón bloqueado o lleno" | Buzones | 4 | DETENIDA | No aplica |
| `ATASCO_ENTRADA` | `LL_PC204_Fault` | "Pieza cruzada en entrada de buzón" | Buzones | 5 | DETENIDA | No aplica |
| `FALLA_SENSOR` | `LL_PC200_Fault` | "Falla de sensor óptico" | Sensores | 6 | DETENIDA | No aplica |
| `SIN_MADERA` | `LL_PC100_NoWood` | "Línea vacía - Falta de madera" | Entrada | 7 | DETENIDA | `EMPTY_LINE_OK` (cuando es menor a 2 min) |

---

## 4. Prioridad y Lógica de Asociación a Tiempos Detenidos

### Jerarquía de Prioridades
Si ocurren múltiples fallas simultáneamente (por ejemplo, una pieza desalineada causa un enclavamiento que luego fuerza al operador a presionar la parada de emergencia), la causa de detención principal debe resolverse por **prioridad de criticidad**:

1. **Prioridad 1 (Seguridad):** Emergencia o puertas de seguridad abiertas.
2. **Prioridad 2 (Motores/Hardware):** Fallas térmicas o de variador.
3. **Prioridad 3 (Enclavamientos):** Bloqueos de equipos adyacentes (`HK_in`).
4. **Prioridad 4 (Atascos en Proceso):** Buzones bloqueados / atascos de material.
5. **Prioridad 5 (Fallas Operacionales/Sensores):** Sensores obstruidos o desalineados.
6. **Prioridad 6 (Falta de madera):** Starvation en la entrada de cepillado.

### Lógica de Asociación (Diagrama de Flujo del Backend)

El siguiente flujo lógico debe ejecutarse cuando el backend detecta el cambio de estado a `DETENIDA`:

```mermaid
graph TD
    A[Estado Línea cambia a DETENIDA] --> B[Obtener lista de alarmas activas del PLC]
    B --> C{¿Hay alarmas activas?}
    C -- No --> D[Registrar causa como PARADA_MANUAL / DESCONOCIDO]
    C -- Sí --> E[Ordenar alarmas activas por Prioridad ASC]
    E --> F[Seleccionar alarma de mayor prioridad id_prioridad = 1]
    F --> G[Asociar alarma como causa_detencion]
    G --> H[Registrar en MongoDB y base SQLite del Turno]
    H --> I[Esperar transición a OPERATIVA]
    I --> J[Calcular duración y cerrar evento]
```

### Algoritmo en Pseudo-código Python

```python
# Lógica para determinar la causa principal durante una detención
def resolver_causa_detencion(alarmas_activas_plc: list) -> dict:
    if not alarmas_activas_plc:
        return {
            "causa_detencion": "PARADA_MANUAL",
            "texto_alarma": "Parada manual u operador sin declarar",
            "area_alarma": "Operación",
            "prioridad": 9
        }
        
    # Tabla de referencia de alarmas mapeadas
    TABLA_ALARMAS = {
        "Seguridad_Ok": {"causa": "PARADA_EMERGENCIA", "text": "Emergencia activa en línea", "area": "Seguridad", "priority": 1},
        "Safety_Gates_OK": {"causa": "PARADA_SEGURIDAD", "text": "Puerta de seguridad abierta", "area": "Seguridad", "priority": 1},
        "LL_Vfd_LoaderLongTfr.Fault": {"causa": "FALLA_VARIADOR", "text": "Falla variador Lug Loader", "area": "Motores", "priority": 2},
        "M_744M1.Fault": {"causa": "FALLA_MOTOR", "text": "Falla térmica motor 744M1", "area": "Motores", "priority": 2},
        "HK_in[150].4": {"causa": "INHIBICION_LINEA", "text": "Línea inhibida por equipo externo", "area": "Enclavamiento", "priority": 3},
        "Buzon_Bloqueado": {"causa": "BUZON_BLOQUEADO", "text": "Buzón bloqueado o lleno", "area": "Buzones", "priority": 4},
        "LL_PC204_Fault": {"causa": "ATASCO_ENTRADA", "text": "Pieza desalineada entrada buzón", "area": "Buzones", "priority": 5},
        "LL_PC200_Fault": {"causa": "FALLA_SENSOR", "text": "Falla sensor de entrada", "area": "Sensores", "priority": 6},
        "LL_PC100_NoWood": {"causa": "SIN_MADERA", "text": "Falta de madera en entrada", "area": "Entrada", "priority": 7}
    }
    
    candidatas = []
    for tag in alarmas_activas_plc:
        if tag in TABLA_ALARMAS:
            candidatas.append(TABLA_ALARMAS[tag])
            
    if not candidatas:
        return {
            "causa_detencion": "OTRAS_FALLAS",
            "texto_alarma": f"Falla no catalogada: {alarmas_activas_plc[0]}",
            "area_alarma": "Desconocido",
            "prioridad": 8
        }
        
    # Ordenar por prioridad de menor número (mayor prioridad)
    candidatas.sort(key=lambda x: x["priority"])
    return {
        "causa_detencion": candidatas[0]["causa"],
        "texto_alarma": candidatas[0]["text"],
        "area_alarma": candidatas[0]["area"],
        "prioridad": candidatas[0]["priority"]
    }
```

---

## 5. Propuesta de Estructura de Datos y Esquema de BD

Para soportar el registro estructurado de estas detenciones, se propone agregar las siguientes colecciones y campos:

### A. MongoDB: Colección `dead_times` (Extensiones sugeridas)
Actualmente registra `timestamp`, `duration`, `type` y `reason`. Se propone expandirlo con los siguientes campos descriptivos:

```json
{
  "_id": "69d5697400d2bc0b63823db2",
  "timestamp": "2026-06-11T14:30:00Z",
  "duration": 182.0, 
  "type": 1, 
  "reason": "ATASCO_ENTRADA",
  "meta_alarma": {
    "tag_alarma": "LL_PC204_Fault",
    "texto_alarma": "Pieza desalineada entrada buzón",
    "area_alarma": "Buzones",
    "prioridad_alarma": 5,
    "es_causa_principal": true
  },
  "shift_instance_id": 439,
  "h_inicio": "2026-06-11T14:30:00.000Z",
  "h_fin": "2026-06-11T14:33:02.000Z"
}
```

### B. SQLite local: Tabla `downtime_alarm_events` (Nueva Tabla)
Esta tabla en la base local `indicadores_turnos.sqlite3` permitirá auditorías locales rápidas y reportes de OEE/Disponibilidad offline.

```sql
CREATE TABLE IF NOT EXISTS downtime_alarm_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shift_instance_id INTEGER,
    production_program_id INTEGER,
    h_inicio TEXT NOT NULL,          -- Timestamp ISO8601 local
    h_fin TEXT,                     -- Timestamp ISO8601 local
    duracion_seg INTEGER DEFAULT 0,
    causa_detencion TEXT NOT NULL,  -- Código corto (e.g. PARADA_EMERGENCIA)
    tag_alarma TEXT,                -- Tag físico del PLC
    texto_hmi TEXT,                 -- Texto visible por el operador
    area TEXT,                      -- Área física de la falla
    prioridad INTEGER,              -- Nivel de prioridad asignado (1-8)
    tipo_detencion INTEGER,         -- 1 = Automática/Falla, 2 = Manual/Operador
    FOREIGN KEY(shift_instance_id) REFERENCES shift_instances(id)
);

CREATE INDEX IF NOT EXISTS idx_downtime_start ON downtime_alarm_events(h_inicio);
CREATE INDEX IF NOT EXISTS idx_downtime_shift ON downtime_alarm_events(shift_instance_id);
```

---

## 6. Siguientes Pasos Recomendados para la Implementación

Una vez aprobado este diagnóstico:
1. **Configuración de Captura PLC:**
   - Modificar el daemon `watch_plc_speed_lug.py` para leer no solo los registros de velocidad y contadores, sino también el bloque de alarma de PLC (puede ser un array de 16/32 alarmas empaquetadas en DINT).
   - Enviar este array de booleanos activos en el payload del POST a `/api/speed/lug-counter-snapshot` (o crear un endpoint dedicado como `/api/downtime/event`).
2. **Desarrollo del Servicio Backend:**
   - Crear un `downtime_service.py` que escuche las transiciones del estado de la línea.
   - Implementar el algoritmo de resolución de causas por prioridad cuando el estado cambie de `OPERATIVA` a `DETENIDA` y viceversa.
3. **Actualización de la Interfaz:**
   - Modificar los endpoints `/api/turno/dead-times-auto` y los reportes de turnos para exponer estos nuevos campos a los tableros del frontend, permitiendo al operador ver gráficamente la distribución de fallas por causa raíz (Diagrama de Pareto de Detenciones).
