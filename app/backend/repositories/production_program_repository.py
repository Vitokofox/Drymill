from typing import List, Dict, Any, Optional
import json
from core.sqlite import get_sqlite_conn

def create_production_program(shift_instance_id: int, status: str, machine_shares_json: str, created_at: str) -> int:
    with get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO production_programs (
                shift_instance_id, version, machine_shares_json, status, created_at, updated_at
            ) VALUES (?, 1, ?, ?, ?, ?)
            """,
            (shift_instance_id, machine_shares_json, status, created_at, created_at)
        )
        conn.commit()
        return cur.lastrowid

def get_program_by_id(program_id: int) -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            "SELECT * FROM production_programs WHERE id = ?",
            (program_id,)
        ).fetchone()
        return dict(row) if row else None

def get_active_program_for_shift(shift_instance_id: int) -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            "SELECT * FROM production_programs WHERE shift_instance_id = ? AND status != 'CLOSED' ORDER BY id DESC LIMIT 1",
            (shift_instance_id,)
        ).fetchone()
        return dict(row) if row else None

def get_programs_for_shift(shift_instance_id: int) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM production_programs WHERE shift_instance_id = ? ORDER BY id DESC",
            (shift_instance_id,)
        ).fetchall()
        return [dict(row) for row in rows]

def get_latest_program_any_status(shift_instance_id: int) -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            "SELECT * FROM production_programs WHERE shift_instance_id = ? ORDER BY id DESC LIMIT 1",
            (shift_instance_id,)
        ).fetchone()
        return dict(row) if row else None

def update_program_status(program_id: int, status: str, updated_at: str) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "UPDATE production_programs SET status = ?, updated_at = ? WHERE id = ?",
            (status, updated_at, program_id)
        )
        conn.commit()

def close_program(program_id: int, updated_at: str) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "UPDATE production_programs SET status = 'CLOSED', updated_at = ? WHERE id = ?",
            (updated_at, program_id)
        )
        conn.commit()

def get_program_segments(program_id: int) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM production_program_segments WHERE program_id = ? ORDER BY inicio ASC",
            (program_id,)
        ).fetchall()
        return [dict(row) for row in rows]

def clear_program_segments(program_id: int) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "DELETE FROM production_program_segments WHERE program_id = ?",
            (program_id,)
        )
        conn.commit()

def save_program_segments(program_id: int, segments: List[Dict[str, Any]], created_at: str) -> None:
    with get_sqlite_conn() as conn:
        # First clear existing
        conn.execute(
            "DELETE FROM production_program_segments WHERE program_id = ?",
            (program_id,)
        )
        
        # Insert new
        for seg in segments:
            conn.execute(
                """
                INSERT INTO production_program_segments (
                    program_id, nombre, inicio, termino, escuadria_cepilladora, escuadria_sorter, activo, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    program_id,
                    seg["nombre"],
                    seg["inicio"],
                    seg["termino"],
                    seg["escuadria_cepilladora"],
                    seg["escuadria_sorter"],
                    1 if seg.get("activo", True) else 0,
                    created_at
                )
            )
        conn.commit()

def deactivate_all_programs_for_shift(shift_instance_id: int, updated_at: str) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "UPDATE production_programs SET status = 'CLOSED', updated_at = ? WHERE shift_instance_id = ?",
            (updated_at, shift_instance_id)
        )
        conn.commit()
