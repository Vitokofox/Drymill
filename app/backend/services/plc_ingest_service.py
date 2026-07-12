from datetime import datetime
from typing import Dict, Any, Optional
from core.logging import logger
import repositories.postgres_turno_repository as pg_turno_repo
import repositories.postgres_programa_repository as pg_prog_repo
import repositories.postgres_plc_repository as pg_plc_repo

def _parse_datetime(val: Any) -> Optional[datetime]:
    """
    Parsea de manera robusta un valor a datetime naive.
    """
    if not val:
        return None
    if isinstance(val, datetime):
        dt = val
    else:
        try:
            val_str = str(val).strip()
            cleaned = val_str.replace('Z', '+00:00') if val_str.endswith('Z') else val_str
            dt = datetime.fromisoformat(cleaned)
        except Exception:
            return None
            
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt

def registrar_muestra_plc(payload: Dict[str, Any]) -> Optional[str]:
    """
    Registra una muestra de PLC en PostgreSQL en paralelo con el flujo SQLite.
    Asocia la muestra al turno activo y programa activo si existen.
    """
    # 1. Resolver turno activo y programa activo en PostgreSQL
    id_turno = None
    id_programa = None
    calidad_muestra = "VALIDA"
    motivo_descarte = None

    try:
        active_turn = pg_turno_repo.get_turno_activo()
        if active_turn:
            id_turno = active_turn.get("id_turno")
            active_prog = pg_prog_repo.get_programa_activo_by_turno(id_turno)
            if active_prog:
                id_programa = active_prog.get("id_programa")
    except Exception as e:
        logger.warning("No se pudo obtener el turno/programa activo en PostgreSQL: %s", e)
        # Continuamos con None en los IDs si falla

    # Regla 11: Si no hay programa activo, clasificar como SOSPECHOSA
    if not id_programa:
        calidad_muestra = "SOSPECHOSA"
        motivo_descarte = "Sin programa activo al momento de la muestra"

    source_system = payload.get("source", "PLC")
    tag_origen = payload.get("plc_ip", "")

    # 2. Buscar última muestra válida del mismo programa para calcular deltas
    ultima_muestra = None
    if id_programa:
        try:
            ultima_muestra = pg_plc_repo.get_last_plc_muestra(id_programa)
        except Exception as e:
            logger.warning("Error al buscar la última muestra en PostgreSQL: %s", e)

    # Regla 13: Solo calcular deltas contra la última muestra válida del mismo programa y misma máquina/source/tag
    if ultima_muestra:
        prev_source = ultima_muestra.get("source_system")
        prev_tag = ultima_muestra.get("tag_origen")
        if prev_source != source_system or prev_tag != tag_origen:
            ultima_muestra = None  # Se actúa como línea base con deltas 0

    # 3. Calcular deltas
    deltas = calcular_deltas_contra_muestra_anterior(payload, ultima_muestra)
    
    # Regla 15: Si hay reinicios y deltas negativos, se marcan como SOSPECHOSA
    if deltas.get("is_reset", False):
        calidad_muestra = "SOSPECHOSA"
        motivo_descarte = "Reinicio de contadores del PLC"

    # Preparar el registro para la inserción
    bmw_total = int(payload.get("bmw_total") or 0)
    bmr_total = int(payload.get("bmr_total") or 0)
    
    # Regla 12: Mapeo de variables
    contador_lugs_total = bmw_total
    contador_lugs_llenos_total = bmr_total
    contador_lugs_vacios_total = max(0, bmw_total - bmr_total)
    contador_piezas_total = bmr_total

    fecha_hora_dt = _parse_datetime(payload.get("captured_at")) or datetime.now()

    muestra_data = {
        "id_turno": id_turno,
        "id_programa": id_programa,
        "fecha_hora": fecha_hora_dt,
        "source_system": source_system,
        "maquina": "LUG_LOADER",
        "tag_origen": tag_origen,
        "contador_lugs_total": contador_lugs_total,
        "contador_lugs_llenos_total": contador_lugs_llenos_total,
        "contador_lugs_vacios_total": contador_lugs_vacios_total,
        "contador_piezas_total": contador_piezas_total,
        "delta_lugs_total": deltas.get("delta_lugs_total", 0),
        "delta_lugs_llenos": deltas.get("delta_lugs_llenos", 0),
        "delta_lugs_vacios": deltas.get("delta_lugs_vacios", 0),
        "delta_piezas": deltas.get("delta_piezas", 0),
        "lug_ocupado": bmr_total > 0, # true si el PLC ha contado piezas
        "lug_vacio": (bmw_total - bmr_total) > 0,
        "sensor_presencia_pieza": bmr_total > 0,
        "linea_corriendo": payload.get("loader_operational") if isinstance(payload.get("loader_operational"), bool) else True,
        "linea_detenida": not payload.get("loader_operational") if isinstance(payload.get("loader_operational"), bool) else False,
        "velocidad_instantanea_lpm": float(payload.get("speed_set_lpm")) if payload.get("speed_set_lpm") is not None else None,
        "segundos_desde_muestra_anterior": deltas.get("segundos_desde_muestra_anterior", 0.0),
        "calidad_muestra": calidad_muestra,
        "motivo_descarte": motivo_descarte,
        "raw_payload": payload
    }

    # 4. Insertar la muestra en PostgreSQL
    id_muestra = None
    try:
        id_muestra = pg_plc_repo.insert_plc_muestra(muestra_data)
    except Exception as e:
        logger.error("Error al persistir muestra de PLC en PostgreSQL: %s", e)
        # Lanza la excepción para que el router la capture de forma controlada
        raise

    # 5. Registrar lugs validados si corresponde
    if id_muestra and id_programa:
        try:
            registrar_lug_validado_si_corresponde(payload, id_muestra, id_programa, deltas)
        except Exception as e:
            logger.warning("Error al registrar lugs asociados a la muestra: %s", e)

    return id_muestra

def calcular_deltas_contra_muestra_anterior(payload: Dict[str, Any], ultima_muestra: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Calcula los deltas entre la muestra actual y la anterior.
    Normaliza a naive datetime y verifica reinicios de contadores.
    """
    bmw_curr = int(payload.get("bmw_total") or 0)
    bmr_curr = int(payload.get("bmr_total") or 0)
    bmv_curr = max(0, bmw_curr - bmr_curr)

    if not ultima_muestra:
        return {
            "delta_lugs_total": 0,
            "delta_lugs_llenos": 0,
            "delta_lugs_vacios": 0,
            "delta_piezas": 0,
            "segundos_desde_muestra_anterior": 0.0,
            "is_reset": False,
            "last_bmw_total": 0
        }

    bmw_prev = int(ultima_muestra.get("contador_lugs_total") or 0)
    bmr_prev = int(ultima_muestra.get("contador_lugs_llenos_total") or 0)
    bmv_prev = int(ultima_muestra.get("contador_lugs_vacios_total") or 0)

    delta_lugs_total = bmw_curr - bmw_prev
    delta_lugs_llenos = bmr_curr - bmr_prev
    delta_lugs_vacios = max(0, bmv_curr - bmv_prev)
    delta_piezas = bmr_curr - bmr_prev

    # Regla 15: Comprobar si hay reinicio (algún delta negativo en contadores acumulados reales)
    is_reset = (delta_lugs_total < 0 or delta_lugs_llenos < 0 or delta_piezas < 0)

    if is_reset:
        return {
            "delta_lugs_total": 0,
            "delta_lugs_llenos": 0,
            "delta_lugs_vacios": 0,
            "delta_piezas": 0,
            "segundos_desde_muestra_anterior": 0.0,
            "is_reset": True,
            "last_bmw_total": bmw_prev
        }

    # Calcular tiempo transcurrido en segundos
    dt_curr = _parse_datetime(payload.get("captured_at")) or datetime.now()
    dt_prev = _parse_datetime(ultima_muestra.get("fecha_hora"))
    
    segundos = (dt_curr - dt_prev).total_seconds() if dt_prev else 0.0
    if segundos < 0:
        segundos = 0.0

    return {
        "delta_lugs_total": delta_lugs_total,
        "delta_lugs_llenos": delta_lugs_llenos,
        "delta_lugs_vacios": delta_lugs_vacios,
        "delta_piezas": delta_piezas,
        "segundos_desde_muestra_anterior": segundos,
        "is_reset": False,
        "last_bmw_total": bmw_prev
    }

def registrar_lug_validado_si_corresponde(payload: Dict[str, Any], id_muestra: str, id_programa: str, deltas: Dict[str, Any]) -> None:
    """
    Genera y registra de forma atómica los registros de lugs individuales
    siempre que delta_lugs_total > 0 y exista id_programa activo.
    """
    delta_lugs_total = deltas.get("delta_lugs_total", 0)
    delta_lugs_llenos = deltas.get("delta_lugs_llenos", 0)
    last_bmw_total = deltas.get("last_bmw_total", 0)

    # Regla 16: Crear lugs solo si delta_lugs_total > 0 y last_bmw_total > 0 (tiene muestra previa válida)
    if delta_lugs_total <= 0 or last_bmw_total <= 0:
        return

    # Limitar para no exceder
    F = min(delta_lugs_llenos, delta_lugs_total)
    
    fecha_hora_dt = _parse_datetime(payload.get("captured_at")) or datetime.now()
    source_system = payload.get("source", "PLC")

    for i in range(1, delta_lugs_total + 1):
        num_lug = last_bmw_total + i
        is_filled = (i <= F)

        lug_data = {
            "id_programa": id_programa,
            "id_muestra": id_muestra,
            "fecha_hora": fecha_hora_dt,
            "numero_lug": num_lug,
            "ocupado": is_filled,
            "cuenta_como_pieza": is_filled,
            "estado": "VALIDADO",
            "source_system": source_system,
            "raw_payload": payload
        }
        
        # Regla 17: ON CONFLICT DO NOTHING manejado por el repositorio
        pg_plc_repo.insert_lug_from_muestra(lug_data)
