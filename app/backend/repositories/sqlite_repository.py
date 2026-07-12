from typing import List, Dict, Any, Optional
from core.sqlite import get_sqlite_conn

def insert_indicadores_shift(
    shift_signature: str,
    shift_date: str,
    shift_name: str,
    shift_start: str,
    shift_end: str,
    colacion: str,
    supervisor: str,
    operador: str,
    total_programs: int,
    total_rows: int,
    total_pieces: int,
    archived_at: str,
    source: str,
    payload_json: str,
    shift_instance_id: Optional[int] = None,
    production_program_id: Optional[int] = None
) -> int:
    with get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO indicadores_shift_history (
                shift_signature, shift_date, shift_name, shift_start, shift_end,
                colacion, supervisor, operador, total_programs, total_rows,
                total_pieces, archived_at, source, payload_json,
                shift_instance_id, production_program_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                shift_signature,
                shift_date,
                shift_name,
                shift_start,
                shift_end,
                colacion,
                supervisor,
                operador,
                total_programs,
                total_rows,
                total_pieces,
                archived_at,
                source,
                payload_json,
                shift_instance_id,
                production_program_id
            )
        )
        conn.commit()
        return cur.lastrowid

def get_indicadores_shift_history(limit: int) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, shift_instance_id, production_program_id, shift_signature, shift_date, shift_name, shift_start, shift_end,
                   colacion, supervisor, operador, total_programs, total_rows,
                   total_pieces, archived_at, source
            FROM indicadores_shift_history
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

def get_indicadores_shift_history_by_id(history_id: int) -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            """
            SELECT id, shift_instance_id, production_program_id, shift_signature, shift_date, shift_name, shift_start, shift_end,
                   colacion, supervisor, operador, total_programs, total_rows,
                   total_pieces, archived_at, source, payload_json
            FROM indicadores_shift_history
            WHERE id = ?
            """,
            (history_id,)
        ).fetchone()
        return dict(row) if row else None

def get_latest_indicadores_shift_history(shift_signature: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        if shift_signature:
            row = conn.execute(
                "SELECT payload_json FROM indicadores_shift_history WHERE shift_signature = ? ORDER BY id DESC LIMIT 1",
                (shift_signature,)
            ).fetchone()
            if row:
                return dict(row)
        
        # Fallback to absolute latest
        row = conn.execute(
            "SELECT payload_json FROM indicadores_shift_history ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

def get_speed_summary_grouped(bucket_minutes: int, fecha: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        query = (
            """
            SELECT shift_date, shift_name,
                   AVG(real_lpm) AS real_lpm_avg,
                   AVG(potential_lpm) AS potential_lpm_avg,
                   SUM(pieces_count) AS speed_pieces_total,
                   SUM(expected_pieces) AS expected_total,
                   MAX(created_at) AS speed_archived_at
            FROM speed_bucket_history
            WHERE bucket_minutes = ?
            """
        )
        params = [bucket_minutes]
        if fecha:
            query += " AND shift_date = ?"
            params.append(fecha)
        query += " GROUP BY shift_date, shift_name"
        
        rows = conn.execute(query, tuple(params)).fetchall()
        return [dict(row) for row in rows]

def get_speed_bucket_history_for_turn(shift_date: str, shift_name: str, bucket_minutes: int) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, shift_instance_id, production_program_id, bucket_start, bucket_end, program_id, program_name,
                   escuadria_cepilladora, escuadria_sorter,
                   real_lpm, potential_lpm, cumplimiento_percent,
                   pieces_count, expected_pieces,
                   bmw_pieces_count, bmr_pieces_count, lug_fill_percent,
                   mongo_pieces_count, top_product_id, top_product_name,
                   created_at
            FROM speed_bucket_history
            WHERE shift_date = ? AND shift_name = ? AND bucket_minutes = ?
            ORDER BY bucket_start ASC
            """,
            (shift_date, shift_name, bucket_minutes)
        ).fetchall()
        return [dict(row) for row in rows]

def delete_speed_bucket_history_by_signature(shift_signature: str, bucket_minutes: int) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "DELETE FROM speed_bucket_history WHERE shift_signature = ? AND bucket_minutes = ?",
            (shift_signature, bucket_minutes)
        )
        conn.commit()

def insert_speed_bucket_history_batch(
    items: List[Dict[str, Any]],
    shift_signature: str,
    date_tag: str,
    shift_name: str,
    bucket_minutes: int,
    now_iso: str,
    shift_instance_id: Optional[int] = None,
    production_program_id: Optional[int] = None
) -> None:
    with get_sqlite_conn() as conn:
        for item in items:
            import json
            conn.execute(
                """
                INSERT INTO speed_bucket_history (
                    shift_signature, shift_date, shift_name, bucket_minutes,
                    bucket_start, bucket_end,
                    program_id, program_name, escuadria_cepilladora, escuadria_sorter,
                    real_lpm, potential_lpm, cumplimiento_percent,
                    pieces_count, expected_pieces,
                    bmw_pieces_count, bmr_pieces_count, lug_fill_percent,
                    mongo_pieces_count, top_product_id, top_product_name,
                    created_at, payload_json,
                    shift_instance_id, production_program_id
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    shift_signature,
                    date_tag,
                    shift_name,
                    bucket_minutes,
                    item.get("bucket_start", ""),
                    item.get("bucket_end", ""),
                    item.get("program_id") or "",
                    item.get("program_name") or "",
                    item.get("escuadria_cepilladora") or "",
                    item.get("escuadria_sorter") or "",
                    item.get("real_lpm", 0),
                    item.get("potential_lpm", 0),
                    item.get("cumplimiento_percent", 0),
                    item.get("pieces_count", 0),
                    item.get("expected_pieces", 0),
                    item.get("bmw_pieces_count", 0),
                    item.get("bmr_pieces_count", 0),
                    item.get("lug_fill_percent", 0),
                    item.get("mongo_pieces_count", 0),
                    item.get("top_product_id") or "",
                    item.get("top_product_name") or "",
                    now_iso,
                    json.dumps(item, ensure_ascii=False),
                    shift_instance_id,
                    production_program_id
                )
            )
        conn.commit()

def insert_lug_counter_snapshot(
    captured_at: str,
    shift_date: str,
    shift_name: str,
    source: str,
    plc_ip: str,
    bmw_total: int,
    bmr_total: int,
    loader_operational: Optional[bool],
    speed_set_lpm: Optional[float],
    payload_json: str,
) -> int:
    with get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO lug_counter_snapshots (
                captured_at, shift_date, shift_name, source, plc_ip,
                bmw_total, bmr_total, loader_operational, speed_set_lpm, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                captured_at,
                shift_date,
                shift_name,
                source,
                plc_ip,
                int(bmw_total or 0),
                int(bmr_total or 0),
                None if loader_operational is None else (1 if loader_operational else 0),
                float(speed_set_lpm) if speed_set_lpm is not None else None,
                payload_json,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)

def get_lug_counter_snapshots_in_range(start_iso: str, end_iso: str) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, captured_at, shift_date, shift_name, source, plc_ip,
                   bmw_total, bmr_total, loader_operational, speed_set_lpm, payload_json
            FROM lug_counter_snapshots
            WHERE captured_at >= ? AND captured_at <= ?
            ORDER BY captured_at ASC
            """,
            (start_iso, end_iso),
        ).fetchall()
        return [dict(row) for row in rows]

def delete_speed_shift_product_history_by_signature(shift_signature: str) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "DELETE FROM speed_shift_product_history WHERE shift_signature = ?",
            (shift_signature,),
        )
        conn.commit()

def insert_speed_shift_product_history(
    shift_signature: str,
    shift_date: str,
    shift_name: str,
    items: List[Dict[str, Any]],
    now_iso: str,
) -> None:
    with get_sqlite_conn() as conn:
        for item in items:
            conn.execute(
                """
                INSERT INTO speed_shift_product_history (
                    shift_signature, shift_date, shift_name,
                    product_id, product_name, pieces_count, share_percent, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    shift_signature,
                    shift_date,
                    shift_name,
                    str(item.get("product_id") or ""),
                    str(item.get("product_name") or ""),
                    int(item.get("pieces_count") or 0),
                    float(item.get("share_percent") or 0.0),
                    now_iso,
                ),
            )
        conn.commit()

def get_speed_shift_product_history(shift_date: str, shift_name: str) -> List[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            """
            SELECT product_id, product_name, pieces_count, share_percent, created_at
            FROM speed_shift_product_history
            WHERE shift_date = ? AND shift_name = ?
            ORDER BY pieces_count DESC, product_name ASC
            """,
            (shift_date, shift_name),
        ).fetchall()
        return [dict(row) for row in rows]

def execute_simple_query(query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    """Helper for arbitrary SQL queries in verification or diagnostics."""
    with get_sqlite_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

def update_indicadores_shift_payload(shift_signature: str, payload_json: str) -> None:
    with get_sqlite_conn() as conn:
        conn.execute(
            "UPDATE indicadores_shift_history SET payload_json = ? WHERE shift_signature = ?",
            (payload_json, shift_signature)
        )
        conn.commit()

def get_indicadores_shift_history_by_signature(shift_signature: str) -> Optional[Dict[str, Any]]:
    with get_sqlite_conn() as conn:
        row = conn.execute(
            "SELECT * FROM indicadores_shift_history WHERE shift_signature = ? ORDER BY id DESC LIMIT 1",
            (shift_signature,)
        ).fetchone()
        return dict(row) if row else None

def get_closed_shift_by_range(start_iso: str, end_iso: str, tolerance_seconds: int = 60) -> Optional[Dict[str, Any]]:
    from services.shift_service import parse_iso_or_none
    start_dt = parse_iso_or_none(start_iso)
    end_dt = parse_iso_or_none(end_iso)
    if not start_dt or not end_dt:
        return None
    with get_sqlite_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM shift_instances WHERE status IN ('CLOSED', 'ARCHIVED') ORDER BY id DESC"
        ).fetchall()
        for row in rows:
            shift = dict(row)
            if not shift.get("start_time") or not shift.get("end_time"):
                continue
            s_time = parse_iso_or_none(shift["start_time"])
            e_time = parse_iso_or_none(shift["end_time"])
            if not s_time or not e_time:
                continue
            if abs((start_dt - s_time).total_seconds()) <= tolerance_seconds and abs((end_dt - e_time).total_seconds()) <= tolerance_seconds:
                return shift
    return None
