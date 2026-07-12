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

def create_turno(data: Dict[str, Any]) -> str:
    """
    Registra un nuevo turno en PostgreSQL.
    Retorna el ID del turno (id_turno) creado como un string.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    
    fecha_turno = data.get("fecha_turno")
    turno = data.get("turno")
    jornada = data.get("jornada")
    id_supervisor = _clean_uuid(data.get("id_supervisor"))
    id_operador = _clean_uuid(data.get("id_operador"))
    hora_inicio = data.get("hora_inicio")
    hora_fin = data.get("hora_fin")
    hora_colacion = data.get("hora_colacion")
    estado = data.get("estado", "BORRADOR")
    observaciones = data.get("observaciones")
    creado_por = data.get("creado_por")
    actualizado_por = data.get("actualizado_por")

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO turnos (
                        fecha_turno, turno, jornada, id_supervisor, id_operador,
                        hora_inicio, hora_fin, hora_colacion, estado, observaciones, creado_por, actualizado_por
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    ) RETURNING id_turno;
                    """,
                    (
                        fecha_turno,
                        turno,
                        jornada,
                        id_supervisor,
                        id_operador,
                        hora_inicio,
                        hora_fin,
                        hora_colacion,
                        estado,
                        observaciones,
                        creado_por,
                        actualizado_por
                    )
                )
                res = cur.fetchone()
                return str(res[0])
    except Exception as e:
        logger.error("Error en create_turno(): %s", e)
        raise
    finally:
        conn.close()

def get_turno_activo() -> Optional[Dict[str, Any]]:
    """
    Obtiene el turno activo actualmente ('ACTIVO') en PostgreSQL.
    Retorna el registro serializado como diccionario o None.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT t.*, s.nombre AS supervisor, o.nombre AS operador
                    FROM turnos t
                    LEFT JOIN supervisores s ON s.id_supervisor = t.id_supervisor
                    LEFT JOIN operadores o ON o.id_operador = t.id_operador
                    WHERE t.estado = 'ACTIVO' LIMIT 1;
                    """
                )
                row = cur.fetchone()
                if row:
                    import os
                    if os.environ.get("BYPASS_AUTO_CLOSE") != "true":
                        hora_fin = row.get("hora_fin")
                        if hora_fin:
                            from datetime import datetime
                            now = datetime.now(hora_fin.tzinfo) if hora_fin.tzinfo else datetime.now()
                            if now >= hora_fin:
                                # Cerrar automáticamente programas activos de este turno
                                cur.execute(
                                    """
                                    UPDATE programas
                                    SET estado = 'CERRADO',
                                        hora_fin = %s,
                                        updated_at = NOW()
                                    WHERE id_turno = %s AND estado = 'ACTIVO';
                                    """,
                                    (hora_fin, row["id_turno"])
                                )
                                # Cerrar el turno
                                cur.execute(
                                    """
                                    UPDATE turnos
                                    SET estado = 'CERRADO',
                                        hora_fin = %s,
                                        observaciones = COALESCE(observaciones || E'\n', '') || 'Turno cerrado automáticamente por expiración de horario.',
                                        updated_at = NOW()
                                    WHERE id_turno = %s;
                                    """,
                                    (hora_fin, row["id_turno"])
                                )
                                logger.info("Turno %s cerrado automáticamente por expiración de horario (%s)", row["id_turno"], hora_fin)
                                return None
                return _serialize_row(row)
    except Exception as e:
        logger.error("Error en get_turno_activo(): %s", e)
        raise
    finally:
        conn.close()

def get_turno_by_id(id_turno: str) -> Optional[Dict[str, Any]]:
    """
    Busca un turno por su ID único en PostgreSQL.
    """
    id_clean = _clean_uuid(id_turno)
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
                    SELECT t.*, s.nombre AS supervisor, o.nombre AS operador
                    FROM turnos t
                    LEFT JOIN supervisores s ON s.id_supervisor = t.id_supervisor
                    LEFT JOIN operadores o ON o.id_operador = t.id_operador
                    WHERE t.id_turno = %s;
                    """,
                    (id_clean,)
                )
                row = cur.fetchone()
                return _serialize_row(row)
    except Exception as e:
        logger.error("Error en get_turno_by_id(): %s", e)
        raise
    finally:
        conn.close()

def update_turno(id_turno: str, data: Dict[str, Any]) -> None:
    """
    Actualiza los campos de un turno en PostgreSQL basándose en el ID proporcionado.
    Los campos no especificados o nulos en el parámetro data conservan sus valores previos.
    """
    current = get_turno_by_id(id_turno)
    if not current:
        raise ValueError(f"No se encontró el turno con ID {id_turno}")
    
    fecha_turno = data.get("fecha_turno") or current.get("fecha_turno")
    turno = data.get("turno") or current.get("turno")
    jornada = data.get("jornada") or current.get("jornada")
    
    id_supervisor = _clean_uuid(data.get("id_supervisor")) if "id_supervisor" in data else current.get("id_supervisor")
    id_operador = _clean_uuid(data.get("id_operador")) if "id_operador" in data else current.get("id_operador")
    
    hora_inicio = data.get("hora_inicio") or current.get("hora_inicio")
    hora_fin = data.get("hora_fin") or current.get("hora_fin")
    hora_colacion = data.get("hora_colacion") if "hora_colacion" in data else current.get("hora_colacion")
    estado = data.get("estado") or current.get("estado")
    observaciones = data.get("observaciones") if "observaciones" in data else current.get("observaciones")
    actualizado_por = data.get("actualizado_por") if "actualizado_por" in data else current.get("actualizado_por")
    
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE turnos
                    SET fecha_turno = %s,
                        turno = %s,
                        jornada = %s,
                        id_supervisor = %s,
                        id_operador = %s,
                        hora_inicio = %s,
                        hora_fin = %s,
                        hora_colacion = %s,
                        estado = %s,
                        observaciones = %s,
                        actualizado_por = %s,
                        updated_at = NOW()
                    WHERE id_turno = %s;
                    """,
                    (
                        fecha_turno,
                        turno,
                        jornada,
                        id_supervisor,
                        id_operador,
                        hora_inicio,
                        hora_fin,
                        hora_colacion,
                        estado,
                        observaciones,
                        actualizado_por,
                        id_turno
                    )
                )
    except Exception as e:
        logger.error("Error en update_turno(): %s", e)
        raise
    finally:
        conn.close()

def close_turno(id_turno: str, hora_fin: Any, observaciones: Optional[str] = None) -> None:
    """
    Cierra un turno actualizando su estado a 'CERRADO', registrando la hora de término real
    y observaciones adicionales si se proveen.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                if observaciones is not None:
                    cur.execute(
                        """
                        UPDATE turnos
                        SET estado = 'CERRADO',
                            hora_fin = %s,
                            observaciones = %s,
                            updated_at = NOW()
                        WHERE id_turno = %s;
                        """,
                        (hora_fin, observaciones, id_turno)
                    )
                else:
                    cur.execute(
                        """
                        UPDATE turnos
                        SET estado = 'CERRADO',
                            hora_fin = %s,
                            updated_at = NOW()
                        WHERE id_turno = %s;
                        """,
                        (hora_fin, id_turno)
                    )
    except Exception as e:
        logger.error("Error en close_turno(): %s", e)
        raise
    finally:
        conn.close()

def list_turnos(limit: int = 50) -> List[Dict[str, Any]]:
    """
    Lista los turnos almacenados en PostgreSQL ordenados por fecha y hora de inicio de forma descendente.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT t.*, s.nombre AS supervisor, o.nombre AS operador
                    FROM turnos t
                    LEFT JOIN supervisores s ON s.id_supervisor = t.id_supervisor
                    LEFT JOIN operadores o ON o.id_operador = t.id_operador
                    ORDER BY t.fecha_turno DESC, t.hora_inicio DESC LIMIT %s;
                    """,
                    (limit,)
                )
                rows = cur.fetchall()
                return _serialize_rows(rows)
    except Exception as e:
        logger.error("Error en list_turnos(): %s", e)
        raise
    finally:
        conn.close()

def get_turno_by_fecha_y_nombre(fecha_turno: Any, turno_name: str) -> Optional[Dict[str, Any]]:
    """
    Busca un turno por fecha_turno y nombre (turno) en PostgreSQL.
    """
    conn = get_postgres_conn()
    if conn is None:
        return None
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT * FROM turnos WHERE fecha_turno = %s AND turno = %s LIMIT 1;",
                    (fecha_turno, turno_name)
                )
                row = cur.fetchone()
                return _serialize_row(row)
    except Exception as e:
        logger.error("Error en get_turno_by_fecha_y_nombre(): %s", e)
        raise
    finally:
        conn.close()

