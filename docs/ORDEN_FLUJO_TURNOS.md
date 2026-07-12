# Orden de Flujo de Turnos y Programación de Consumo

Este documento detalla el diseño técnico y operativo del flujo consolidado de asignación de turnos e ingreso de programas de consumo en DryMill 2.0.

---

## 1. Flujo Operativo Unificado

Toda la gestión operativa de los turnos de producción y programas se ha consolidado en una única vista principal: [turnos_tablero.html](file:///e:/Drymill_2.0/src/frontend/turnos_tablero.html). 

El tablero está estructurado de arriba a abajo siguiendo el orden de prioridad de las operaciones del supervisor:

1. **Turno Vigente (Panel de Estado e Indicadores)**
   - Muestra el nombre del turno, el horario real de ejecución, el supervisor y el operador a cargo.
   - Presenta tarjetas de KPI en tiempo real (FO%, FU%, FR%, piezas producidas, minutos sin madera y el programa actualmente activo).
   - Incluye una **Alerta de Estado Dinámica** en la parte superior:
     - **Debe configurar turno** (Rojo / Bad): Se despliega si no hay datos de turno configurados o si faltan campos obligatorios.
     - **Configurar programa** (Naranja / Warn): Se despliega si el turno está configurado pero no se ha cargado ningún tramo de programa de consumo.
     - **Turno operativo** (Verde / Ok): Se despliega cuando tanto el turno como su respectivo programa de consumo están correctamente definidos.

2. **Configuración de Turno (Panel Inline)**
   - Formulario directo sin ventanas emergentes.
   - Contiene los campos obligatorios: `Nombre turno`, `Inicio`, `Termino`, `Colacion`, `Supervisor` y `Operador`.
   - Incluye autocompletado y sugerencias dinámicas mediante un `<datalist>` que carga al personal registrado desde `/api/config/staff`.
   - Permite guardar o cargar el turno vigente de manera directa.

3. **Programa de Consumo (Panel Inline)**
   - Formulario y tabla interactiva para definir los tramos horaria de escuadría cepilladora y sorter.
   - Permite agregar tramos con cálculo dinámico de preview y ordenación cronológica automática.
   - Botón **Limpiar programa** para vaciar todos los tramos con un clic (con confirmación previa).
   - Botón **Guardar programas del turno** que despliega un resumen estructurado para confirmar el programa completo antes de guardarlo en la base de datos.

4. **Turnos Creados / Presets**
   - Lista compacta de turnos preestablecidos (ej. Turno 1, Turno 2, Turno Especial).
   - Botón **Activar** para cargar el preset seleccionado como el turno actual.

5. **Historial de Turnos**
   - Agregación de KPI promedio e historial general con filtros de fecha, bucket y paginación para visualizar los turnos archivados y descargar los datos en formato CSV.

---

## 2. Validaciones Temporales (Cruce de Medianoche)

Para garantizar la consistencia matemática al ingresar horarios, tanto en el frontend (JS) como en el backend (Python) se han implementado las siguientes validaciones, preparadas para soportar turnos nocturnos que cruzan el límite de la medianoche (24:00):

### A. Linealización de Horarios
Para verificar la contención de un horario dentro del turno se utiliza el siguiente algoritmo:
- Si el inicio del turno ($S$) es menor que el término ($E$): El horario $T$ está dentro si y solo si:
  $$S \le T \le E$$
- Si el inicio del turno ($S$) es mayor que el término ($E$) (cruce de medianoche): El horario $T$ está dentro si y solo si:
  $$T \ge S \quad \text{o} \quad T \le E$$

### B. Validación de Colación
- La hora de colación debe encontrarse estrictamente dentro del rango de inicio y término del turno vigente (calculado con la lógica de linealización).

### C. Validación de Tramos del Programa
- **Sin Traslapes**: Cada nuevo tramo del programa se subdivide en intervalos lineales de un día. El sistema verifica mediante la intersección de sub-intervalos que ningún tramo activo se traslape con otro.
- **Rango del Turno**: Cada tramo debe estar completamente contenido dentro del horario del turno configurado. Si el turno va de `20:00` a `08:00`, un tramo de `22:00` a `02:00` es válido, pero un tramo de `07:00` a `09:00` es rechazado.

---

## 3. Asociación de Programa al Turno Vigente

Para asegurar que un programa de consumo pertenezca inequívocamente al turno activo, cada vez que se guarda o modifica un programa de consumo, el sistema asocia de forma automática metadatos correspondientes al turno vigente:
- **`shift_signature`**: Firma única del turno, estructurada como `{fecha}_{nombre_turno}_{hora_inicio}_{hora_fin}`.
- **`shift_date`**: Fecha del turno en formato `YYYY-MM-DD`.
- **`shift_name`**: Nombre descriptivo del turno.
- **`updated_at`**: Timestamp ISO que indica el momento de la actualización.

### Acción de Limpieza
Al ejecutar **Limpiar programa**, el sistema:
1. Pide confirmación al usuario en la interfaz.
2. Envía una petición con la lista de tramos vacía.
3. El backend actualiza la firma del turno correspondiente (`shift_signature`) y guarda la configuración del programa vacía pero asociada al turno vigente.

---

## 4. Endpoints de la API Involucrados

| Endpoint | Método | Descripción | Seguridad |
| --- | --- | --- | --- |
| `/api/config/shift` | `GET` | Obtener la configuración del turno vigente | `X-API-Key` |
| `/api/config/shift` | `POST` | Guardar la configuración del turno vigente (con validaciones de campos y colación) | `X-API-Key` |
| `/api/config/shift-presets` | `GET` | Obtener la lista de presets de turnos creados | `X-API-Key` |
| `/api/config/shift-presets` | `POST` | Agregar o actualizar un preset de turno | `X-API-Key` |
| `/api/config/consumo-programa` | `GET` | Cargar la lista de tramos del programa y metadatos del turno asociado | `X-API-Key` |
| `/api/config/consumo-programa` | `POST` | Guardar o limpiar el programa de consumo (con validación de tramos, traslapes y asociación de metadatos) | `X-API-Key` |
| `/api/config/consumo-programa/kpis` | `GET` | Obtener los KPIs calculados por tramos del programa para un día | `X-API-Key` |
| `/api/config/staff` | `GET` | Obtener la nómina de supervisores y operadores configurados | `X-API-Key` |
| `/api/turnos/tabla` | `GET` | Cargar la lista histórica de turnos archivados | `X-API-Key` |
