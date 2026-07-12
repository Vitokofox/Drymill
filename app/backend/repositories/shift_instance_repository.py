from typing import List, Dict, Any, Optional
from core.sqlite import get_sqlite_conn

def create_shift_instance(data: Dict[str, Any]) -> int:
    with get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO shift_instances (
                nombre, inicio, termino, colacion, supervisor, operador,
                line_fill_green_percent, line_fill_amber_percent, status,
                start_time, end_time, created_at, updated_at, shift_signature,
                jornada, observaciones_inicio, observaciones_cierre
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["nombre"],
                data["inicio"],
                data["termino"],
                data["colacion"],
                data.get("supervisor"),
                data.get("operador"),
                data.get("line_fill_green_percent", 95.0),
                data.get("line_fill_amber_percent", 80.0),
                data["status"],
                data.get("start_time"),
                data.get("end_time"),
                data["created_at"],
                data["updated_at"],
                data.get("shift_signature"),
                data.get("jornada"),
                data.get("observaciones_inicio"),
                data.get("observaciones_cierre")
            )
        )
        conn.commit()
        return cur.lastrowid

def update_shift_instance(instance_id: int, data: Dict[str, Any]) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            """
            UPDATE shift_instances
            SET nombre = ?, inicio = ?, termino = ?, colacion = ?,
                supervisor = ?, operador = ?, line_fill_green_percent = ?,
                line_fill_amber_percent = ?, status = ?, start_time = ?,
                end_time = ?, updated_at = ?, shift_signature = ?,
                jornada = ?, observaciones_inicio = ?, observaciones_cierre = ?
            WHERE id = ?
            """,
            (
                data["nombre"],
                data["inicio"],
                data["termino"],
                data["colacion"],
                data.get("supervisor"),
                data.get("operador"),
                data.get("line_fill_green_percent", 95.0),
                data.get("line_fill_amber_percent", 80.0),
                data["status"],
                data.get("start_time"),
                data.get("end_time"),
                data["updated_at"],
                data.get("shift_signature"),
                data.get("jornada"),
                data.get("observaciones_inicio"),
                data.get("observaciones_cierre"),
                instance_id
            )
        )
        conn.commit()

def get_active_shift_instance() -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            "SELECT * FROM shift_instances WHERE status = 'ACTIVE' LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

def get_latest_open_shift_instance() -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            """
            SELECT *
            FROM shift_instances
            WHERE status IN ('ACTIVE', 'DRAFT')
            ORDER BY
                CASE status WHEN 'ACTIVE' THEN 0 ELSE 1 END,
                id DESC
            LIMIT 1
            """
        ).fetchone()
        return dict(row) if row else None

def get_shift_instance_by_id(instance_id: int) -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            "SELECT * FROM shift_instances WHERE id = ?",
            (instance_id,)
        ).fetchone()
        return dict(row) if row else None

def get_shift_instances_history(limit: int = 50) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM shift_instances WHERE status IN ('CLOSED', 'ARCHIVED') ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

def get_all_shift_instances(limit: int = 100) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM shift_instances ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

def archive_shift_instance(instance_id: int, updated_at: str) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "UPDATE shift_instances SET status = 'ARCHIVED', updated_at = ? WHERE id = ?",
            (updated_at, instance_id)
        )
        conn.commit()

def close_shift_instance(instance_id: int, end_time: str, status: str = "CLOSED", observaciones_cierre: Optional[str] = None) -> None:
    with get_sqlite_conn() as conn:
        if observaciones_cierre is not None:
            conn.execute(
                """
                UPDATE shift_instances 
                SET status = ?, end_time = ?, updated_at = ?, observaciones_cierre = ? 
                WHERE id = ?
                """,
                (status, end_time, end_time, observaciones_cierre, instance_id)
            )
        else:
            conn.execute(
                "UPDATE shift_instances SET status = ?, end_time = ?, updated_at = ? WHERE id = ?",
                (status, end_time, end_time, instance_id)
            )
        conn.commit()

def insert_shift_event(instance_id: Optional[int], event_type: str, description: str, created_at: str) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "INSERT INTO shift_events (shift_instance_id, event_type, description, created_at) VALUES (?, ?, ?, ?)",
            (instance_id, event_type, description, created_at)
        )
        conn.commit()

def get_shift_events(instance_id: int) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM shift_events WHERE shift_instance_id = ? ORDER BY id DESC",
            (instance_id,)
        ).fetchall()
        return [dict(row) for row in rows]
