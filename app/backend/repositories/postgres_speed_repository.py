import uuid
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
    a tipos nativos de Python para asegurar la correcta serialización a JSON.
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

def _serialize_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Aplica _serialize_row a una lista de registros.
    """
    return [r for r in (_serialize_row(row) for row in rows) if r is not None]

def insert_velocidad_programa(row: Dict[str, Any]) -> str:
    """
    Inserta un registro individual de velocidad por programa en PostgreSQL.
    Retorna el id_velocidad creado.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    
    id_turno = _clean_uuid(row.get("id_turno"))
    id_programa = _clean_uuid(row.get("id_programa"))
    bucket_minutos = int(row.get("bucket_minutos", 10))
    fecha_inicio = row.get("fecha_inicio")
    fecha_fin = row.get("fecha_fin")
    
    lugs_total = int(row.get("lugs_total", 0))
    lugs_llenos = int(row.get("lugs_llenos", 0))
    lugs_vacios = int(row.get("lugs_vacios", 0))
    lugs_validos = int(row.get("lugs_validos", 0))
    piezas_detectadas = int(row.get("piezas_detectadas", 0))
    
    velocidad_real_lpm = float(row.get("velocidad_real_lpm", 0.0))
    potencial_lpm = float(row.get("potencial_lpm", 0.0))
    cumplimiento_pct = float(row.get("cumplimiento_pct", 0.0))
    
    segundos_operando = int(row.get("segundos_operando", 0))
    segundos_detenido = int(row.get("segundos_detenido", 0))
    calidad_calculo = row.get("calidad_calculo", "VALIDO")

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO velocidad_programa (
                        id_turno, id_programa, bucket_minutos, fecha_inicio, fecha_fin,
                        lugs_total, lugs_llenos, lugs_vacios, lugs_validos, piezas_detectadas,
                        velocidad_real_lpm, potencial_lpm, cumplimiento_pct, segundos_operando, segundos_detenido, calidad_calculo
                    ) VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s
                    ) RETURNING id_velocidad;
                    """,
                    (
                        id_turno, id_programa, bucket_minutos, fecha_inicio, fecha_fin,
                        lugs_total, lugs_llenos, lugs_vacios, lugs_validos, piezas_detectadas,
                        velocidad_real_lpm, potencial_lpm, cumplimiento_pct, segundos_operando, segundos_detenido, calidad_calculo
                    )
                )
                res = cur.fetchone()
                return str(res[0])
    except Exception as e:
        logger.error("Error en insert_velocidad_programa(): %s", e)
        raise
    finally:
        conn.close()

def insert_velocidad_programa_batch(rows: List[Dict[str, Any]], conn: Optional[psycopg.Connection] = None) -> None:
    """
    Inserta una lista de registros de velocidad por programa en PostgreSQL.
    Si se provee una conexión (conn), se asume que la transacción se maneja externamente.
    """
    if not rows:
        return

    should_close = False
    if conn is None:
        conn = get_postgres_conn()
        if conn is None:
            raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
        should_close = True

    try:
        # Si la conexión se maneja internamente, iniciamos el contexto de transacción
        cursor_context = conn if should_close else conn.cursor()
        
        with cursor_context as cur_or_conn:
            # Si es el cursor obtenido de conn.cursor(), lo usamos directamente.
            # Si es la conexión en el bloque with conn, obtenemos un cursor.
            cur = cur_or_conn if not should_close else cur_or_conn.cursor()
            
            # Mapeamos los datos de cada fila para el insert
            params = []
            for row in rows:
                id_turno = _clean_uuid(row.get("id_turno"))
                id_programa = _clean_uuid(row.get("id_programa"))
                bucket_minutos = int(row.get("bucket_minutos", 10))
                fecha_inicio = row.get("fecha_inicio")
                fecha_fin = row.get("fecha_fin")
                
                lugs_total = int(row.get("lugs_total", 0))
                lugs_llenos = int(row.get("lugs_llenos", 0))
                lugs_vacios = int(row.get("lugs_vacios", 0))
                lugs_validos = int(row.get("lugs_validos", 0))
                piezas_detectadas = int(row.get("piezas_detectadas", 0))
                
                velocidad_real_lpm = float(row.get("velocidad_real_lpm", 0.0))
                potencial_lpm = float(row.get("potencial_lpm", 0.0))
                cumplimiento_pct = float(row.get("cumplimiento_pct", 0.0))
                
                segundos_operando = int(row.get("segundos_operando", 0))
                segundos_detenido = int(row.get("segundos_detenido", 0))
                calidad_calculo = row.get("calidad_calculo", "VALIDO")
                
                params.append((
                    id_turno, id_programa, bucket_minutos, fecha_inicio, fecha_fin,
                    lugs_total, lugs_llenos, lugs_vacios, lugs_validos, piezas_detectadas,
                    velocidad_real_lpm, potencial_lpm, cumplimiento_pct, segundos_operando, segundos_detenido, calidad_calculo
                ))
            
            cur.executemany(
                """
                INSERT INTO velocidad_programa (
                    id_turno, id_programa, bucket_minutos, fecha_inicio, fecha_fin,
                    lugs_total, lugs_llenos, lugs_vacios, lugs_validos, piezas_detectadas,
                    velocidad_real_lpm, potencial_lpm, cumplimiento_pct, segundos_operando, segundos_detenido, calidad_calculo
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (id_programa, bucket_minutos, fecha_inicio, fecha_fin) DO UPDATE SET
                    lugs_total = EXCLUDED.lugs_total,
                    lugs_llenos = EXCLUDED.lugs_llenos,
                    lugs_vacios = EXCLUDED.lugs_vacios,
                    lugs_validos = EXCLUDED.lugs_validos,
                    piezas_detectadas = EXCLUDED.piezas_detectadas,
                    velocidad_real_lpm = EXCLUDED.velocidad_real_lpm,
                    potencial_lpm = EXCLUDED.potencial_lpm,
                    cumplimiento_pct = EXCLUDED.cumplimiento_pct,
                    segundos_operando = EXCLUDED.segundos_operando,
                    segundos_detenido = EXCLUDED.segundos_detenido,
                    calidad_calculo = EXCLUDED.calidad_calculo,
                    created_at = NOW();
                """,
                params
            )
            if not should_close:
                cur.close()
    except Exception as e:
        logger.error("Error en insert_velocidad_programa_batch(): %s", e)
        raise
    finally:
        if should_close:
            conn.close()

def delete_velocidad_turno_bucket(id_turno: str, bucket_minutos: int, conn: Optional[psycopg.Connection] = None) -> None:
    """
    Elimina los registros de velocidad en PostgreSQL para un turno y duración de bucket específicos.
    Si se provee una conexión (conn), se asume que la transacción se maneja externamente.
    """
    id_clean = _clean_uuid(id_turno)
    if not id_clean:
        return

    should_close = False
    if conn is None:
        conn = get_postgres_conn()
        if conn is None:
            raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
        should_close = True

    try:
        cursor_context = conn if should_close else conn.cursor()
        with cursor_context as cur_or_conn:
            cur = cur_or_conn if not should_close else cur_or_conn.cursor()
            cur.execute(
                """
                DELETE FROM velocidad_programa
                WHERE id_turno = %s AND bucket_minutos = %s;
                """,
                (id_clean, int(bucket_minutos))
            )
            if not should_close:
                cur.close()
    except Exception as e:
        logger.error("Error en delete_velocidad_turno_bucket(): %s", e)
        raise
    finally:
        if should_close:
            conn.close()

def get_velocidad_programa(id_programa: str, bucket_minutos: int) -> List[Dict[str, Any]]:
    """
    Consulta los registros de velocidad para un programa específico y tamaño de bucket,
    leyendo de la vista vw_velocidad_programa_detalle ordenados por fecha_inicio.
    """
    id_clean = _clean_uuid(id_programa)
    if not id_clean:
        return []
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
        
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT * FROM vw_velocidad_programa_detalle
                    WHERE id_programa = %s AND bucket_minutos = %s
                    ORDER BY fecha_inicio ASC;
                    """,
                    (id_clean, int(bucket_minutos))
                )
                rows = cur.fetchall()
                return _serialize_rows(rows)
    except Exception as e:
        logger.error("Error en get_velocidad_programa(): %s", e)
        raise
    finally:
        conn.close()

def get_velocidad_turno(id_turno: str, bucket_minutos: int) -> List[Dict[str, Any]]:
    """
    Consulta los registros de velocidad para un turno específico y tamaño de bucket,
    leyendo de la vista vw_velocidad_programa_detalle ordenados por fecha_inicio.
    """
    id_clean = _clean_uuid(id_turno)
    if not id_clean:
        return []
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
        
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT * FROM vw_velocidad_programa_detalle
                    WHERE id_turno = %s AND bucket_minutos = %s
                    ORDER BY fecha_inicio ASC;
                    """,
                    (id_clean, int(bucket_minutos))
                )
                rows = cur.fetchall()
                return _serialize_rows(rows)
    except Exception as e:
        logger.error("Error en get_velocidad_turno(): %s", e)
        raise
    finally:
        conn.close()

def get_muestras_for_turno_speed(id_turno: str) -> List[Dict[str, Any]]:
    """
    Obtiene las muestras de PLC asociadas a un turno para calcular segundos_operando/segundos_detenido,
    excluyendo muestras con calidad_muestra = 'DESCARTADA'.
    """
    id_clean = _clean_uuid(id_turno)
    if not id_clean:
        return []
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
        
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT fecha_hora, linea_corriendo, linea_detenida, delta_lugs_total, segundos_desde_muestra_anterior
                    FROM plc_muestras
                    WHERE id_turno = %s AND calidad_muestra != 'DESCARTADA'
                    ORDER BY fecha_hora ASC;
                    """,
                    (id_clean,)
                )
                rows = cur.fetchall()
                return _serialize_rows(rows)
    except Exception as e:
        logger.error("Error en get_muestras_for_turno_speed(): %s", e)
        raise
    finally:
        conn.close()
