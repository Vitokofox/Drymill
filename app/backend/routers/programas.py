from fastapi import APIRouter, Depends, HTTPException, status
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from core.security import verify_api_key
from core.logging import logger
from core.postgres import get_postgres_conn
from psycopg.rows import dict_row
import services.turno_programa_service as tp_srv
import repositories.postgres_programa_repository as pg_prog_repo
from schemas.programa_schema import ProgramaCreateSchema, ProgramaUpdateSchema, ProgramaCloseSchema

# Crear el router con seguridad y tags
router = APIRouter(dependencies=[Depends(verify_api_key)], tags=["programas"])

@router.get("/api/turnos/{id_turno}/programas")
def get_programas_por_turno(id_turno: str):
    """
    Lista todos los programas asociados a un turno específico en PostgreSQL.
    """
    try:
        programas = tp_srv.listar_programas_turno(id_turno)
        return {
            "status": "ok",
            "source": "postgres",
            "programas": programas
        }
    except Exception as e:
        logger.error(f"Error al listar programas del turno {id_turno}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")

@router.get("/api/program/current")
def get_current_program_pg():
    """
    Obtiene el programa activo del turno activo actualmente en PostgreSQL.
    Si no hay turno activo o programa activo, retorna una respuesta controlada.
    """
    try:
        active_shift = tp_srv.obtener_turno_activo()
        active_program = None
        if active_shift:
            active_program = tp_srv.obtener_programa_activo(active_shift["id_turno"])
        return {
            "status": "ok",
            "source": "postgres",
            "program": active_program
        }
    except Exception as e:
        logger.error(f"Error al obtener el programa activo en PostgreSQL: {e}", exc_info=True)
        return {
            "status": "ok",
            "source": "postgres",
            "program": None
        }

@router.post("/api/turnos/{id_turno}/programas")
def create_programa_pg(id_turno: str, payload: ProgramaCreateSchema):
    """
    Crea un nuevo programa bajo un turno en PostgreSQL, aplicando las reglas de negocio.
    """
    try:
        id_programa = tp_srv.crear_programa(id_turno, payload.model_dump())
        return {
            "status": "ok",
            "id_programa": id_programa,
            "message": "Programa creado exitosamente en PostgreSQL"
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error al crear programa para el turno {id_turno}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")

@router.put("/api/programas/{id_programa}")
def update_programa_pg(id_programa: str, payload: ProgramaUpdateSchema):
    """
    Actualiza la información de un programa en PostgreSQL.
    """
    try:
        tp_srv.actualizar_programa(id_programa, payload.model_dump(exclude_unset=True))
        return {
            "status": "ok",
            "message": "Programa actualizado exitosamente en PostgreSQL"
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error al actualizar el programa {id_programa}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")

@router.post("/api/programas/{id_programa}/close")
def close_programa_pg(id_programa: str, payload: Optional[ProgramaCloseSchema] = None):
    """
    Cierra el programa especificado en PostgreSQL registrando su hora de término real.
    """
    try:
        data = payload.model_dump(exclude_unset=True) if payload else {}
        tp_srv.cerrar_programa(id_programa, data)
        return {
            "status": "ok",
            "message": "Programa cerrado exitosamente en PostgreSQL"
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error al cerrar el programa {id_programa}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")

@router.get("/api/dashboard/active-program")
def get_active_program_dashboard():
    """
    Retorna la información del programa activo y sus KPIs calculados
    únicamente dentro de su ventana de tiempo.
    """
    try:
        # 1. Obtener turno activo
        active_shift = tp_srv.obtener_turno_activo()
        if not active_shift:
            return {
                "turno": None,
                "programa_activo": None
            }

        # 2. Obtener programa activo
        id_turno = active_shift["id_turno"]
        active_prog = tp_srv.obtener_programa_activo(id_turno)
        if not active_prog:
            return {
                "turno": active_shift,
                "programa_activo": None
            }

        id_programa = active_prog["id_programa"]

        # Parsear tiempos del programa
        def to_local_naive(dt_val) -> datetime:
            if not dt_val:
                return None
            if isinstance(dt_val, str):
                dt_val = datetime.fromisoformat(dt_val.replace('Z', '+00:00') if dt_val.endswith('Z') else dt_val)
            if dt_val.tzinfo is not None:
                from core.config import UTC_OFFSET_HOURS
                from datetime import timezone
                utc_dt = dt_val.astimezone(timezone.utc).replace(tzinfo=None)
                return utc_dt - timedelta(hours=UTC_OFFSET_HOURS)
            return dt_val

        start_dt = to_local_naive(active_prog["hora_inicio"])
        end_dt = to_local_naive(active_prog.get("hora_fin")) or datetime.now()

        # Calcular colación y rango de tiempo
        shift_start = to_local_naive(active_shift["hora_inicio"])
        colacion_time = active_prog.get("hora_colacion") or active_shift.get("hora_colacion")
        if colacion_time:
            if isinstance(colacion_time, str):
                parts = colacion_time.split(":")
                ch, cm = int(parts[0]), int(parts[1])
            else:
                ch, cm = colacion_time.hour, colacion_time.minute
        else:
            ch, cm = 13, 0
            if active_shift.get("jornada") == "NOCHE":
                ch, cm = 1, 0
            
        colacion_start = shift_start.replace(hour=ch, minute=cm, second=0, microsecond=0)
        if colacion_start < shift_start:
            colacion_start += timedelta(days=1)
        colacion_end = colacion_start + timedelta(minutes=30)

        # Función de intersección
        def calcular_interseccion_minutos(start1: datetime, end1: datetime, start2: datetime, end2: datetime) -> float:
            overlap_start = max(start1, start2)
            overlap_end = min(end1, end2)
            if overlap_start < overlap_end:
                return (overlap_end - overlap_start).total_seconds() / 60.0
            return 0.0

        minutos_programa_calendario = max(0.0, (end_dt - start_dt).total_seconds() / 60.0)
        minutos_colacion_en_programa = calcular_interseccion_minutos(start_dt, end_dt, colacion_start, colacion_end)
        minutos_programa_maquina_base = max(0.0, minutos_programa_calendario - minutos_colacion_en_programa)

        # 3. Query de muestras del PLC
        conn = get_postgres_conn()
        if not conn:
            raise RuntimeError("No se pudo conectar a PostgreSQL")

        samples = []
        first_row = None
        last_row = None
        velocidad_programada_lpm = None

        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                # Obtener todas las muestras del programa activo
                cur.execute(
                    """
                    SELECT fecha_hora, segundos_desde_muestra_anterior, delta_piezas,
                           linea_corriendo, linea_detenida, velocidad_instantanea_lpm, calidad_muestra,
                           contador_lugs_total, contador_lugs_llenos_total, delta_lugs_total, delta_lugs_llenos
                    FROM plc_muestras
                    WHERE id_programa = %s
                    ORDER BY fecha_hora ASC;
                    """,
                    (id_programa,)
                )
                samples = cur.fetchall()

                # Obtener la primera muestra válida para contadores
                cur.execute(
                    """
                    SELECT contador_lugs_total, contador_lugs_llenos_total
                    FROM plc_muestras
                    WHERE id_programa = %s AND calidad_muestra = 'VALIDA'
                      AND contador_lugs_total IS NOT NULL AND contador_lugs_llenos_total IS NOT NULL
                    ORDER BY fecha_hora ASC, created_at ASC
                    LIMIT 1;
                    """,
                    (id_programa,)
                )
                first_row = cur.fetchone()

                # Obtener la última muestra válida para contadores
                cur.execute(
                    """
                    SELECT contador_lugs_total, contador_lugs_llenos_total
                    FROM plc_muestras
                    WHERE id_programa = %s AND calidad_muestra = 'VALIDA'
                      AND contador_lugs_total IS NOT NULL AND contador_lugs_llenos_total IS NOT NULL
                    ORDER BY fecha_hora DESC, created_at DESC
                    LIMIT 1;
                    """,
                    (id_programa,)
                )
                last_row = cur.fetchone()

                # Obtener setpoint del PLC desde raw_payload
                cur.execute(
                    """
                    SELECT (raw_payload->>'speed_set_lpm')::numeric AS speed_set_lpm
                    FROM plc_muestras
                    WHERE id_programa = %s AND (raw_payload->>'speed_set_lpm') IS NOT NULL
                    ORDER BY fecha_hora DESC, created_at DESC
                    LIMIT 1;
                    """,
                    (id_programa,)
                )
                sp_row = cur.fetchone()
                if sp_row and sp_row["speed_set_lpm"] is not None:
                    velocidad_programada_lpm = float(sp_row["speed_set_lpm"])

        # Recorrer muestras para calcular tiempos y velocidad real limpia
        segundos_detenido_total = 0.0
        segundos_operando_total = 0.0
        clean_pieces = 0
        clean_seconds = 0.0

        MIN_VELOCIDAD_LIMPIA_LPM = 15.0

        for s in samples:
            ts = s["fecha_hora"]
            ts_naive = to_local_naive(ts)
            
            in_col = (colacion_start <= ts_naive < colacion_end)
            if in_col:
                continue

            segundos = float(s["segundos_desde_muestra_anterior"] or 0.0)

            # Clasificar parada
            is_stopped = (
                s.get("linea_detenida") is True or 
                s.get("linea_corriendo") is False or 
                s.get("velocidad_instantanea_lpm") is None or 
                float(s.get("velocidad_instantanea_lpm") or 0.0) <= 0.0
            )

            if is_stopped:
                segundos_detenido_total += segundos
            else:
                segundos_operando_total += segundos
                
                # Exclusiones de velocidad real limpia:
                # - rampas de partida (velocidad_instantanea_lpm < MIN_VELOCIDAD_LIMPIA_LPM)
                # - calidad != VALIDA
                is_ramp = float(s.get("velocidad_instantanea_lpm") or 0.0) < MIN_VELOCIDAD_LIMPIA_LPM
                if not is_ramp and s.get("calidad_muestra") == "VALIDA":
                    clean_pieces += int(s.get("delta_piezas") or 0)
                    clean_seconds += segundos

        # Calcular velocidad real limpia (LPM)
        velocidad_real_limpia_lpm = 0.0
        if clean_seconds > 0.0:
            velocidad_real_limpia_lpm = clean_pieces / (clean_seconds / 60.0)

        # Lugs del programa
        first_bmw = int(first_row["contador_lugs_total"] or 0) if first_row else 0
        first_bmr = int(first_row["contador_lugs_llenos_total"] or 0) if first_row else 0
        last_bmw = int(last_row["contador_lugs_total"] or 0) if last_row else 0
        last_bmr = int(last_row["contador_lugs_llenos_total"] or 0) if last_row else 0

        diff_bmr = last_bmr - first_bmr
        diff_bmw = last_bmw - first_bmw

        if diff_bmr >= 0 and diff_bmw >= 0 and first_row and last_row:
            lugs_total_programa = diff_bmr
            lugs_llenos_programa = diff_bmw
        else:
            # Fallback en caso de reset o ausencia de muestras válidas completas
            lugs_total_programa = sum(int(s.get("delta_lugs_llenos") or 0) for s in samples)
            lugs_llenos_programa = sum(int(s.get("delta_lugs_total") or 0) for s in samples)

        lugs_vacios_programa = max(0, lugs_total_programa - lugs_llenos_programa)

        cumplimiento_lugs_percent = 0.0
        if lugs_total_programa > 0:
            cumplimiento_lugs_percent = (lugs_llenos_programa / lugs_total_programa) * 100.0

        # Potencial
        potencial_linea_lpm = float(active_prog.get("potencial_lpm") or 0.0)
        if potencial_linea_lpm <= 0 and "maquinas" in active_prog:
            try:
                potencial_linea_lpm = sum(
                    float(m["potencial_lpm"]) * float(m.get("porcentaje_aporte", 70.0 if m["maquina"] == "CEPILLADORA" else 30.0)) / 100.0
                    for m in active_prog["maquinas"]
                )
            except Exception:
                pass

        # Cumplimiento velocidad
        cumplimiento_velocidad_percent = 0.0
        if potencial_linea_lpm > 0.0:
            cumplimiento_velocidad_percent = (velocidad_real_limpia_lpm / potencial_linea_lpm) * 100.0

        # Diferencia de programada vs potencial
        diferencia_programada_vs_potencial_lpm = None
        if velocidad_programada_lpm is not None:
            diferencia_programada_vs_potencial_lpm = velocidad_programada_lpm - potencial_linea_lpm

        # Downtime KPIs
        minutos_detenido_programa = segundos_detenido_total / 60.0
        minutos_operativo_programa = max(0.0, minutos_programa_maquina_base - minutos_detenido_programa)

        disponibilidad_programa_percent = 0.0
        if minutos_programa_maquina_base > 0.0:
            disponibilidad_programa_percent = (minutos_operativo_programa / minutos_programa_maquina_base) * 100.0

        # Lugs vs potencial (futura metrica opcional)
        lugs_esperados = potencial_linea_lpm * minutos_programa_maquina_base
        cumplimiento_lugs_vs_potencial_percent = 0.0
        if lugs_esperados > 0.0:
            cumplimiento_lugs_vs_potencial_percent = (lugs_llenos_programa / lugs_esperados) * 100.0

        return {
            "turno": active_shift,
            "programa_activo": {
                "id_programa": id_programa,
                "orden_programa": active_prog.get("orden_programa"),
                "hora_inicio": active_prog.get("hora_inicio"),
                "hora_fin": active_prog.get("hora_fin"),
                "potencial_linea_lpm": round(potencial_linea_lpm, 2),
                "velocidad_programada_lpm": round(velocidad_programada_lpm, 2) if velocidad_programada_lpm is not None else None,
                "diferencia_programada_vs_potencial_lpm": round(diferencia_programada_vs_potencial_lpm, 2) if diferencia_programada_vs_potencial_lpm is not None else None,
                "velocidad_real_limpia_lpm": round(velocidad_real_limpia_lpm, 2),
                "cumplimiento_velocidad_percent": round(cumplimiento_velocidad_percent, 2),
                "lugs_total_programa": int(lugs_total_programa),
                "lugs_llenos_programa": int(lugs_llenos_programa),
                "lugs_vacios_programa": int(lugs_vacios_programa),
                "cumplimiento_lugs_percent": round(cumplimiento_lugs_percent, 2),
                "cumplimiento_lugs_vs_potencial_percent": round(cumplimiento_lugs_vs_potencial_percent, 2),
                "minutos_programa_calendario": round(minutos_programa_calendario, 1),
                "minutos_colacion_en_programa": round(minutos_colacion_en_programa, 1),
                "minutos_programa_maquina_base": round(minutos_programa_maquina_base, 1),
                "minutos_detenido_programa": round(minutos_detenido_programa, 1),
                "minutos_operativo_programa": round(minutos_operativo_programa, 1),
                "disponibilidad_programa_percent": round(disponibilidad_programa_percent, 2),
                "maquinas": active_prog.get("maquinas", [])
            }
        }
    except Exception as e:
        logger.error("Error al calcular KPIs del programa activo: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")
