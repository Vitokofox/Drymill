# Guía de Referencia de Indicadores Instantáneos DryMill

## Propósito
Este documento y el Excel asociado (`KPI_Guia_Referencia_Instantaneos.xlsx`) son herramientas de referencia para:
1. Entender cómo se calculan los KPIs en DryMill de forma detallada.
2. Identificar qué datos son críticos y dónde vienen.
3. Realizar ajustes seguros en parametrización sin romper la lógica.
4. Auditar y validar que los cálculos sean correctos.

**Nota**: Este archivo está diseñado para técnicos, supervisores y jefes de área.

---

## Indicadores Principales (Instantáneos)

### 1. Piezas/min instantáneo
- **Definición**: Cantidad de piezas producidas en el minuto actual.
- **Fórmula**: `Piezas en minuto actual / 1`
- **Ventana**: Por minuto (actualizando en tiempo real).
- **Validación**: Si ≥ 0, es válido. Rango normal: 80-120 para máquina operando bien.
- **Fuente**: Contador de visión (datalogger_products).

### 2. % Llenado
- **Definición**: Relación entre piezas reales vs meta esperada en ese minuto.
- **Fórmula**: `(Piezas/min real / Meta piezas/min) × 100`
- **Meta piezas/min**: Se obtiene de `kpi_model.json` (mezcla de máquinas).
- **Ejemplo**: Si meta=100 pzas/min y realidad=80 pzas/min → % llenado = 80%.
- **Validación**: Rango normal 80-100%. Bajo 60% = alerta, sobre 120% = máquina sobre-rinde.

### 3. FO (Factor Operación)
- **Definición**: Tiempo en que máquina estuvo en capacidad teórica vs tiempo total turno.
- **Fórmula**: `Tiempo potencial / Tiempo máquina`
- **Ventana**: Acumulado durante el turno.
- **Rango normal**: 0.60 - 0.85 (60-85% del turno).
- **Impacto**: Bajo FO = máquina no usó su potencial (paros, TM, ritmo lento).

### 4. FU (Factor Uso)
- **Definición**: Tiempo efectivamente operativo (sin paros) vs tiempo máquina.
- **Fórmula**: `(Tiempo máquina - Tiempo muerto) / Tiempo máquina`
- **Rango normal**: 0.75 - 0.95 (75-95% disponible).
- **Impacto**: Si FU baja, hay demasiado tiempo muerto registrado.

### 5. Ritmo instantáneo
- **Definición**: Velocidad de máquina basada en tiempo potencial real vs operativo.
- **Fórmula**: `Tiempo potencial / Tiempo operativo`
- **Rango normal**: 0.8 - 1.2 (máquina opera entre 80-120% de ritmo planeado).
- **Nota**: Es un indicador de eficiencia de máquina, no de volumen.

### 6. Rendimiento %
- **Definición**: Cuánto se produjo del material que se procesó.
- **Fórmula**: `(Volumen producción / Volumen consumo) × 100`
- **Rango normal**: 60-85% (según escuadría y máquina).
- **Ejemplo**: Cepilladora en escuadría 45x120→19x85 típicamente rinde 65-75%.

### 7. IR % (Índice Rendimiento)
- **Definición**: Producción vs volumen equivalente entrada (reajustado por escuadría).
- **Fórmula**: `(Volumen producción / Volumen RE%) × 100`
- **Rango normal**: 70-90%.
- **Diferencia vs Rendimiento**: IR es más preciso porque ajusta por pérdida de escuadría esperada.

---

## Ejemplo Práctico: Minuto 1

**Escenario**: Cepilladora, T1, escuadría 45x120 → 19x85, meta mix 100 pzas/min.

### Datos de entrada en Minuto 1:
- Piezas contadas: 80 piezas
- Tiempo máquina: 180 min (todo el turno)
- Tiempo muerto acumulado: 0 min (todavía sin paros)
- Volumen consumo: 80 × 0.00525 m³/pza = 0.42 m³
- Volumen producción: 80 × 0.00341 m³/pza = 0.273 m³
- Volumen RE% (equiv entrada): 80 × 0.00458 m³/pza = 0.366 m³

### Cálculos instantáneos en Minuto 1:
1. **Piezas/min**: 80 pzas / 1 min = **80 pzas/min** ✓ (dentro de rango)
2. **% Llenado**: (80 / 100) × 100 = **80%** (bajo meta, pero aceptable)
3. **Rendimiento %**: (0.273 / 0.42) × 100 = **65%** (normal para máquina)
4. **IR %**: (0.273 / 0.366) × 100 = **74.6%** (dentro de rango esperado)
5. **FO**: Tiempo potencial ~54 min / 180 min = **0.30** (aún bajo, es inicio turno)
6. **FU**: (180 - 0) / 180 = **1.0** (sin paros, máximo disponible)
7. **Ritmo**: 54 / 1 = **54** (muy alto, pero esperado en inicio; estabiliza después)

### Interpretación:
- ✓ Máquina operando correctamente.
- ⚠ % Llenado bajo (80%). Si continúa así, revisar si meta es realista o máquina necesita ajuste.
- ✓ Rendimiento OK, escuadría está correcta.

---

## Fuentes de Datos Críticas

| Variable | Fuente | Actualización | Riesgo |
|----------|--------|---------------|--------|
| Piezas/min | datalogger_products (visión) | Tiempo real | Si cámara desconecta: 0 piezas |
| Tiempo máquina | shift_config (manual inicio) | Inicio turno | Nunca cambiar a mitad turno |
| Tiempo muerto | dm_events (registro automático) | Tiempo real | Si sistema no registra: TM invisible |
| Volumen consumo/prod | Cálculo desde piezas × geometría | Por pieza | Depende 100% de escuadría correcta |
| Meta mix | kpi_model.json | Configurable | Ver "Ajustes seguros" |
| Escuadría input/output | escuadria_potential.json | Config | Cambiar SOLO si máquina cambia proceso |

---

## Ajustes Seguros por Rol

### Supervisor/Jefe de Área
**Puedes cambiar:**
- `Meta mix piezas/min`: En `kpi_model.json`
  - Ejemplo: Si lug loader se cambia de 126 a 140 pzas/min, actualizar `lug_loader_lpm: 140`
  - Impacto: % llenado se recalcula para todo el turno subsecuente.
  
- `Capacidad Lug Loader`: En `kpi_model.json`
  - Rango permitido: 100-150 pzas/min.
  - **Acción**: Contactar con Tech. para actualizar y reiniciar servicio.

**NO puedes cambiar** (riesgo de romper KPIs):
- Tiempo máquina: Se fija en inicio turno.
- Tiempo muerto: Es automático. Si hay error, contactar Soporte.
- Volumen consumo/producción: Automáticos. NO editar.
- Escuadría: SOLO si hay cambio real en máquina (ej. cambio de cuchilla).

### Técnico/Admin
**Responsable de:**
- Validar que fuentes de datos (conexión con datalogger, eventos TM) funcionan.
- Actualizar `escuadria_potential.json` si cambia proceso.
- Revisar `kpi_model.json` y calibrar potenciales reales.
- Ejecutar tests de consistencia (ver sección "Validaciones").

---

## Cómo Validar que Todo Está Correcto

### Test 1: Coherencia Temporal
Después de un turno completo, verificar:
```
Piezas acumuladas = suma de todas las piezas por minuto
```
Si no coincide: hay gap en contador o reinicio no registrado.

### Test 2: Balance de Volúmenes
```
Volumen consumo acum ≈ piezas × escuadría input
Volumen producción acum ≈ piezas × escuadría output
```
Si difiere >5%: escuadría está mal configurada.

### Test 3: Coherencia de Ratios
```
Rendimiento % debe estar dentro de rango de máquina.
IR % debe ser cercano a Rendimiento (máquina/escuadría sin cambios).
```
Si IR >> Rendimiento: hay issue en cálculo volumen RE%.

### Test 4: Alerta de KPIs Fuera de Rango
Si alguno de estos ocurre, investigar:
- % Llenado < 50% por 2 minutos seguidos.
- FU < 60% en un turno (mucho TM).
- Rendimiento < 40% (escuadría o máquina con problema).

---

## Pasos para Hacer Ajustes Seguros

### Caso 1: Cambiar Meta Mix (Supervisor)
1. Abrir `kpi_model.json` en editor de texto.
2. Buscar: `"lug_loader_lpm": 126`
3. Cambiar a nuevo valor (ej. 140).
4. Guardar archivo.
5. **Reiniciar backend** (servicio DryMill).
6. Verificar en `/api/config/kpi-model` que nuevo valor aparece.
7. ✓ Nuevo % llenado se calcula con nueva meta.

### Caso 2: Cambiar Escuadría (Técnico)
1. Si máquina cambia de proceso en mitad de turno:
   - Aceptar que datos hasta cambio son para escuadría antigua.
   - Crear "evento" de cambio con timestamp.
   - **Después** del turno, actualizar `escuadria_potential.json`.
2. Editar archivo y buscar máquina (ej. "cepilladora").
3. Cambiar `"input_escuadria": "45x120"` a nueva (ej. `"50x100"`).
4. Cambiar `"output_escuadria": "19x85"` a nueva (ej. `"20x88"`).
5. Cambiar potencial si es diferente (ej. `"potential_lpm": 140` → `135`).
6. Guardar y reiniciar backend.
7. ✓ Cálculos subsecuentes usan nuevas escuadrías.

### Caso 3: Validar Datos Sospechosos (Admin)
Si KPI está fuera de rango normal:
1. Abrir archivo de ejemplo en Excel (hoja "Ejemplo turno completo").
2. Simular minuto problemático con datos reales.
3. Comparar resultado esperado vs resultado en sistema.
4. Si diferencia > 5%:
   - Revisar fuente de datos (¿está actualizada?).
   - Revisar última sincronización de datalogger.
   - Revisar que no haya cambios sin registrar.

---

## Resumen: Reglas de Oro

1. **Nunca edites directamente un KPI calculado**. Siempre edita las variables de entrada.
2. **Antes de cambiar parámetros, consulta la tabla de "Ajustes seguros"**.
3. **Si un KPI está fuera de rango, investigar la fuente, no "ajustar" el KPI**.
4. **Siempre reinicia el servicio después de cambiar archivos de configuración**.
5. **Documentar cualquier cambio manual** (fecha, quién, por qué) para auditoría.
6. **Validar con ejemplo en Excel** si la lógica de cambio es correcta antes de aplicar en producción.

---

## Contacto y Escalaciones

- **Error en contador piezas**: Revisar conexión cámara, contactar Soporte Visión.
- **Tiempo muerto no registra**: Revisar eventos en MongoDB, contactar Tech.
- **KPI calculado diferente al esperado**: Usar Excel de ejemplo, abrir ticket técnico.
- **Cambio de máquina/escuadría**: Contactar Tech. para actualizar configuración.

---

Última actualización: 16 de abril de 2026
Versión: 1.0
