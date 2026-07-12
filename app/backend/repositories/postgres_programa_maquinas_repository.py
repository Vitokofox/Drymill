import uuid
import datetime
import decimal
from typing import Any, Dict, List, Optional
import psycopg
from psycopg.rows import dict_row

from core.postgres import get_postgres_conn
from core.logging import logger

def _clean_uuid(val: Any) -> Optional[str]:
    """Normalize a UUID-like value to string or None."""
    if not val:
        return None
    val_str = str(val).strip()
    return val_str or None

def _serialize_row(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Convert PostgreSQL types to JSON-serializable Python types."""
    if not row:
        return None
    res: Dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, uuid.UUID):
            res[k] = str(v)
        elif isinstance(v, (datetime.datetime, datetime.date)):
            res[k] = v.isoformat()
        elif isinstance(v, decimal.Decimal):
            res[k] = float(v)
        else:
            res[k] = v
    return res

def _serialize_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Apply _serialize_row to a list of rows."""
    return [_serialize_row(r) for r in rows if r is not None]

def create_programa_maquina(data: Dict[str, Any], conn: Optional[psycopg.Connection] = None) -> str:
    """Insert a record into programa_maquinas and return its id.

    Expected keys in *data*:
        - programa_id (required, UUID of the parent program)
        - maquina (required, e.g. CEPILLADORA or SORTER)
        - escuadria_id (required)
        - producto_id (required)
        - potencial_lpm (required, historic snapshot)
        - porcentaje_aporte (required, float)
        - activo (optional, default True)
    """
    programa_id = _clean_uuid(data.get("programa_id") or data.get("id_programa"))
    maquina = data.get("maquina")
    escuadria_id = _clean_uuid(data.get("escuadria_id") or data.get("id_escuadria"))
    producto_id = _clean_uuid(data.get("producto_id") or data.get("id_producto"))
    potencial_lpm = data.get("potencial_lpm")
    porcentaje_aporte = data.get("porcentaje_aporte")
    activo = data.get("activo", True)

    if maquina not in ('CEPILLADORA', 'SORTER'):
        raise ValueError(f"Invalid machine name: {maquina}")

    if not all([programa_id, maquina, escuadria_id, producto_id, potencial_lpm is not None, porcentaje_aporte is not None]):
        raise ValueError("Missing required fields for programa_maquina")

    should_close = False
    if conn is None:
        conn = get_postgres_conn()
        if conn is None:
            raise RuntimeError("Unable to obtain Postgres connection")
        should_close = True

    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO programa_maquinas (
                programa_id, maquina, escuadria_id, producto_id, potencial_lpm, porcentaje_aporte, activo
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id;
            """,
            (programa_id, maquina, escuadria_id, producto_id, potencial_lpm, porcentaje_aporte, activo),
        )
        row = cur.fetchone()
        cur.close()
        if should_close:
            conn.commit()
        return str(row[0])
    except Exception as e:
        logger.error("Error in create_programa_maquina(): %s", e)
        if should_close:
            conn.rollback()
        raise
    finally:
        if should_close:
            conn.close()

def list_maquinas_by_programa(programa_id: str) -> List[Dict[str, Any]]:
    """Return all maquina records linked to a given programa."""
    prog_id = _clean_uuid(programa_id)
    if not prog_id:
        return []
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("Unable to obtain Postgres connection")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT * FROM programa_maquinas WHERE programa_id = %s ORDER BY maquina;
                    """,
                    (prog_id, ),
                )
                rows = cur.fetchall()
                return _serialize_rows(rows)
    except Exception as e:
        logger.error("Error in list_maquinas_by_programa(): %s", e)
        raise
    finally:
        conn.close()

def get_programa_maquina(id_programa_maquina: str) -> Optional[Dict[str, Any]]:
    """Fetch a single programa_maquina record by its primary key id."""
    id_pm = _clean_uuid(id_programa_maquina)
    if not id_pm:
        return None
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("Unable to obtain Postgres connection")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT * FROM programa_maquinas WHERE id = %s;
                    """,
                    (id_pm, ),
                )
                row = cur.fetchone()
                return _serialize_row(row)
    except Exception as e:
        logger.error("Error in get_programa_maquina(): %s", e)
        raise
    finally:
        conn.close()

def delete_programa_maquina(id_programa_maquina: str) -> None:
    """Delete a programa_maquina record."""
    id_pm = _clean_uuid(id_programa_maquina)
    if not id_pm:
        raise ValueError("Invalid id_programa_maquina")
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("Unable to obtain Postgres connection")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM programa_maquinas WHERE id = %s;
                    """,
                    (id_pm, ),
                )
    except Exception as e:
        logger.error("Error in delete_programa_maquina(): %s", e)
        raise
    finally:
        conn.close()
