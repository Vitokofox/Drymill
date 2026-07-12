# Plantilla de calculo de indicadores (consumo)

Archivo generado:
- Plantilla_Calculo_Indicadores_DryMill.xlsx

## Objetivo
Esta plantilla replica la logica base del Excel original (FO/FU/Ritmo/Rendimiento/IR) y agrega la meta final por mezcla de maquinas:

Meta final usada = MIN(meta dinamica escuadria, meta modelo mezcla, capacidad lug loader)

## Hoja Entrada
Completar solo celdas amarillas.

Campos de entrada:
- Fecha
- Turno
- Tiempo maquina (min)
- Tiempo muerto (min)
- Tiempo potencial (min)
- Volumen consumo (m3)
- Volumen produccion (m3)
- Volumen RE% (m3 eq entrada)
- Piezas totales
- Meta dinamica escuadria (LPM)
- Meta modelo mezcla (LPM)
- Capacidad Lug Loader (LPM)

## Indicadores calculados
- FO = Tiempo potencial / Tiempo maquina
- FU = (Tiempo maquina - Tiempo muerto) / Tiempo maquina
- Factor Ritmo = Tiempo potencial / (Tiempo maquina - Tiempo muerto)
- Piezas/min = Piezas totales / Tiempo maquina
- Productividad Consumo (m3/h) = Volumen consumo * 60 / Tiempo maquina
- Rendimiento % = Volumen produccion / Volumen consumo
- IR % = Volumen produccion / Volumen RE%
- Meta final usada (LPM) = MIN(meta dinamica, meta modelo, lug loader)
- LPM real (pzas/min) = Piezas totales / Tiempo maquina
- Indice rendimiento vs meta % = LPM real / Meta final usada

## Mapeo recomendado desde API
Si quieres cargar datos desde backend:
- Tiempo maquina (min) <- planned_shift_minutes
- Tiempo muerto (min) <- tm_minutes
- Tiempo potencial (min) <- potential_time_minutes
- Volumen consumo (m3) <- consumption_volume_m3
- Volumen produccion (m3) <- production_volume_m3
- Volumen RE% (m3 eq entrada) <- vol_re_m3
- Piezas totales <- produced_pieces
- Meta dinamica escuadria (LPM) <- target_lpm_dynamic
- Meta modelo mezcla (LPM) <- target_lpm_model
- Capacidad Lug Loader (LPM) <- lug_loader_lpm_model

## Hoja Resumen
Muestra KPIs finales para reporte de turno sin editar formulas.
