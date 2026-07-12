# Modelo MES/MOM para Turnos y Programas en DryMill 2.0

## Objetivo

Replantear el manejo de turnos y programas de producción para que el sistema deje de tratar el turno y el programa como configuración estática en JSON y pase a tratarlos como instancias reales de ejecución productiva.

## Problema actual

- El turno vigente depende de archivos JSON de configuración.
- El programa de consumo depende de JSON y no de una entidad productiva asociada al turno real.
- El historial mezcla presets, configuración vigente y resultados archivados.
- La UI de turnos no siempre representa el estado operacional real.

## Modelo propuesto

### 1. Shift preset

Plantilla reusable de turno.

- Fuente actual: shift_presets.json
- Uso: catálogo de plantillas
- No representa producción real

### 2. Shift instance

Instancia real de turno iniciada operacionalmente.

- Tabla: shift_instances
- Estados válidos:
  - DRAFT
  - ACTIVE
  - CLOSED
  - ARCHIVED
- Regla principal:
  - Solo puede existir un shift instance ACTIVE a la vez

### 3. Production program

Programa de producción asociado a un turno real.

- Tabla: production_programs
- Debe tener shift_instance_id
- Estados válidos:
  - EMPTY
  - DRAFT
  - ACTIVE
  - CLOSED
- Regla principal:
  - No puede existir programa ACTIVE sin turno ACTIVE

### 4. Program segment

Tramo horario del programa.

- Tabla: production_program_segments
- Debe tener program_id
- Reglas:
  - no puede salir del horario del turno
  - no puede traslaparse con otro tramo activo
  - debe soportar cruces de medianoche

### 5. Production actuals

Datos reales calculados desde Mongo, STOMP y fuentes PLC.

- No son configuración
- Se consultan y archivan por turno real
- Incluyen velocidad, llenado, piezas, producto mix y eventos

## Tablas MES/MOM

### shift_instances

- id
- nombre
- inicio
- termino
- colacion
- supervisor
- operador
- line_fill_green_percent
- line_fill_amber_percent
- status
- start_time
- end_time
- created_at
- updated_at
- shift_signature

### production_programs

- id
- shift_instance_id
- version
- machine_shares_json
- status
- created_at
- updated_at

### production_program_segments

- id
- program_id
- nombre
- inicio
- termino
- escuadria_cepilladora
- escuadria_sorter
- activo
- created_at

### shift_events

- id
- shift_instance_id
- event_type
- description
- created_at

## Compatibilidad hacia atrás

### /api/config/shift

- Si existe shift instance ACTIVE o DRAFT, lee desde shift_instances.
- Si no existe, cae a shift_config.json.
- Al guardar, sincroniza JSON legacy y crea/actualiza un DRAFT en shift_instances.

### /api/config/consumo-programa

- Si existe shift instance vigente y programa asociado, lee desde production_programs y production_program_segments.
- Si no existe, cae a consumo_programa.json.
- Al guardar, sincroniza JSON legacy y replica en el modelo MES cuando hay turno vigente.

### /api/turnos/tabla

- Debe seguir funcionando sobre históricos archivados.
- En siguientes etapas se diferenciará explícitamente turno ACTIVE, CLOSED y ARCHIVED en la UI.

## Endpoints MES

### Turnos

- GET /api/turnos/current
- POST /api/turnos/start
- POST /api/turnos/update
- GET /api/turnos/close-preview
- POST /api/turnos/close
- GET /api/turnos/history

### Programas

- GET /api/program/current
- POST /api/program/save
- POST /api/program/activate
- POST /api/program/clear

## Estado de implementación actual

### Etapa 1 completada

- Tablas MES creadas en SQLite.
- Servicios y repositorios MES operativos.
- Endpoints MES de turnos disponibles.
- Endpoints MES de programa disponibles.
- Compatibilidad básica conectada en /api/config/shift y /api/config/consumo-programa.
- shift_service ya prioriza shift_instances ACTIVE como fuente de turno operacional.
- Logs [Turnos MES Debug] activos en inicio, actualización, guardado de programa, preview y cierre.

### Etapa 2 pendiente

- Hacer que la UI de turnos use explícitamente /api/turnos/current y /api/program/current.
- Separar pestañas:
  - Turno Actual
  - Programa
  - Producción Real
  - Historial
- Mostrar diagnóstico visual completo:
  - turno activo detectado
  - shift_instance_id
  - programa activo
  - program_id
  - cantidad de tramos
  - fuente de datos
  - último guardado

### Etapa 3 pendiente

- Integrar archivado/cierre más rico con históricos y eventos por turno.
- Diferenciar claramente presets vs producción real en turnos_tablero.
- Ajustar /api/turnos/tabla para combinar estados operacionales y archivados sin confusión.

## Reglas de negocio implementadas en esta etapa

- No más de un turno ACTIVE.
- No programa ACTIVE sin turno ACTIVE.
- Todo programa requiere shift_instance_id.
- Todo tramo requiere program_id.
- No tramos fuera del turno.
- No traslapes.
- Soporte de cruce de medianoche vía intervalos partidos.

## Estrategia de migración

1. Mantener JSON como compatibilidad, no como fuente primaria.
2. Resolver estado actual desde SQLite MES.
3. Migrar UI al modelo MES.
4. Mantener históricos actuales mientras se consolida archivado MES.
5. Cuando la UI y los servicios dependan completamente de SQLite, degradar JSON a solo import/export o fallback local.