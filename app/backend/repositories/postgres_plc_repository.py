import uuid
import json
from datetime import datetime, date
from decimal import Decimal
from typing import Optional, List, Dict, Any
import psycopg
from psycopg.rows import dict_row
from core.postgres import get_postgres_conn
from core.logging import logger

def _clean_uuid(val: Any) -> Optional[str]:
    """
    Limpia y valida un identificador UUID, convirtiendo cadenas vacías en None.
    """
    if not val:
        return None
    val_str = str(val).strip()
    if val_str == "":
        return None
    return val_str

def _serialize_row(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Convierte tipos especiales de PostgreSQL (UUID, datetime, Decimal)
    a tipos nativos de Python para asegurar la correcta serialización y manipulación.
    """
    if not row:
        return None
    res = {}
    for k, v in row.items():
        if isinstance(v, uuid.UUID):
            res[k] = str(v)
        elif isinstance(v, (datetime, date)):
            res[k] = v.isoformat()
        elif isinstance(v, Decimal):
            res[k] = float(v)
        else:
            res[k] = v
    return res

def insert_plc_muestra(data: Dict[str, Any]) -> str:
    """
    Inserta una nueva lectura del PLC en la tabla plc_muestras de PostgreSQL.
    Retorna el id_muestra creado.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    
    id_turno = _clean_uuid(data.get("id_turno"))
    id_programa = _clean_uuid(data.get("id_programa"))
    fecha_hora = data.get("fecha_hora") or datetime.now()
    source_system = data.get("source_system", "PLC")
    maquina = data.get("maquina", "LUG_LOADER")
    tag_origen = data.get("tag_origen")
    
    contador_lugs_total = data.get("contador_lugs_total")
    contador_lugs_llenos_total = data.get("contador_lugs_llenos_total")
    contador_lugs_vacios_total = data.get("contador_lugs_vacios_total")
    contador_piezas_total = data.get("contador_piezas_total")
    
    delta_lugs_total = data.get("delta_lugs_total", 0)
    delta_lugs_llenos = data.get("delta_lugs_llenos", 0)
    delta_lugs_vacios = data.get("delta_lugs_vacios", 0)
    delta_piezas = data.get("delta_piezas", 0)
    
    lug_ocupado = data.get("lug_ocupado")
    lug_vacio = data.get("lug_vacio")
    sensor_presencia_pieza = data.get("sensor_presencia_pieza")
    linea_corriendo = data.get("linea_corriendo")
    linea_detenida = data.get("linea_detenida")
    
    velocidad_instantanea_lpm = data.get("velocidad_instantanea_lpm")
    velocidad_linea_m_min = data.get("velocidad_linea_m_min")
    segundos_desde_muestra_anterior = data.get("segundos_desde_muestra_anterior")
    
    calidad_muestra = data.get("calidad_muestra", "VALIDA")
    motivo_descarte = data.get("motivo_descarte")
    
    raw_payload = data.get("raw_payload") or {}
    raw_payload_json = json.dumps(raw_payload) if isinstance(raw_payload, dict) else str(raw_payload)

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO plc_muestras (
                        id_turno, id_programa, fecha_hora, source_system, maquina, tag_origen,
                        contador_lugs_total, contador_lugs_llenos_total, contador_lugs_vacios_total, contador_piezas_total,
                        delta_lugs_total, delta_lugs_llenos, delta_lugs_vacios, delta_piezas,
                        lug_ocupado, lug_vacio, sensor_presencia_pieza, linea_corriendo, linea_detenida,
                        velocidad_instantanea_lpm, velocidad_linea_m_min, segundos_desde_muestra_anterior,
                        calidad_muestra, motivo_descarte, raw_payload
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s, %s
                    ) RETURNING id_muestra;
                    """,
                    (
                        id_turno, id_programa, fecha_hora, source_system, maquina, tag_origen,
                        contador_lugs_total, contador_lugs_llenos_total, contador_lugs_vacios_total, contador_piezas_total,
                        delta_lugs_total, delta_lugs_llenos, delta_lugs_vacios, delta_piezas,
                        lug_ocupado, lug_vacio, sensor_presencia_pieza, linea_corriendo, linea_detenida,
                        velocidad_instantanea_lpm, velocidad_linea_m_min, segundos_desde_muestra_anterior,
                        calidad_muestra, motivo_descarte, raw_payload_json
                    )
                )
                res = cur.fetchone()
                return str(res[0])
    except Exception as e:
        logger.error("Error en insert_plc_muestra(): %s", e)
        raise
    finally:
        conn.close()

def insert_lug_from_muestra(data: Dict[str, Any]) -> None:
    """
    Inserta un registro de lug validado en la tabla lugs de PostgreSQL.
    Usa ON CONFLICT DO NOTHING para evitar fallas de llave única.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    
    id_programa = _clean_uuid(data.get("id_programa"))
    if not id_programa:
        raise ValueError("El id_programa es obligatorio para registrar un lug.")
        
    id_muestra = _clean_uuid(data.get("id_muestra"))
    fecha_hora = data.get("fecha_hora") or datetime.now()
    numero_lug = data.get("numero_lug")
    ocupado = data.get("ocupado", True)
    cuenta_como_pieza = data.get("cuenta_como_pieza", True)
    estado = data.get("estado", "VALIDADO")
    source_system = data.get("source_system", "PLC")
    
    raw_payload = data.get("raw_payload") or {}
    raw_payload_json = json.dumps(raw_payload) if isinstance(raw_payload, dict) else str(raw_payload)

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO lugs (
                        id_programa, id_muestra, fecha_hora, numero_lug,
                        ocupado, cuenta_como_pieza, estado, source_system, raw_payload
                    ) VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s, %s
                    ) ON CONFLICT (id_programa, numero_lug) WHERE numero_lug IS NOT NULL DO NOTHING;
                    """,
                    (
                        id_programa, id_muestra, fecha_hora, numero_lug,
                        ocupado, cuenta_como_pieza, estado, source_system, raw_payload_json
                    )
                )
    except Exception as e:
        logger.error("Error en insert_lug_from_muestra(): %s", e)
        raise
    finally:
        conn.close()

def get_last_plc_muestra(id_programa: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Obtiene la última muestra válida para un programa activo en PostgreSQL.
    Si id_programa es None, retorna None (ya que los deltas deben ser por programa).
    """
    id_clean = _clean_uuid(id_programa)
    if not id_clean:
        return None
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT * FROM plc_muestras
                    WHERE id_programa = %s AND (calidad_muestra = 'VALIDA' OR motivo_descarte = 'Reinicio de contadores del PLC')
                    ORDER BY fecha_hora DESC, created_at DESC
                    LIMIT 1;
                    """,
                    (id_clean,)
                )
                row = cur.fetchone()
                return _serialize_row(row)
    except Exception as e:
        logger.error("Error en get_last_plc_muestra(): %s", e)
        raise
    finally:
        conn.close()
