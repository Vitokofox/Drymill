import json
import time
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, Request, Body
from fastapi.responses import JSONResponse
from bson import ObjectId
from bson.errors import InvalidId
from core.config import UTC_OFFSET_HOURS, FO_RESTRICCIONES_CONFIG_FILE, INDICADORES_HISTORY_DB_FILE
import core.mongo as mongo
import core.stomp as stomp
import core.sqlite as sqlite_core
import services.shift_service as shift_srv
import services.kpi_service as kpi_srv
import services.speed_service as speed_srv
import services.report_service as report_srv
import industrial.sensors as sensors_ind
import repositories.mongo_repository as mongo_repo
import repositories.sqlite_repository as sqlite_repo
import repositories.json_config_repository as json_repo
from core.security import verify_api_key
from routers.reportes import json_response

router = APIRouter(dependencies=[Depends(verify_api_key)])

TODAY_STATS_CACHE_TTL_SECONDS = 15
today_stats_cache = {"ts": 0.0, "shift_key": None, "payload": None}

def _resolve_shift_window_for_fecha(fecha: str = None) -> dict:
    now_local = datetime.now()
    if fecha:
        day_local = datetime.strptime(fecha, "%Y-%m-%d")
    else:
        day_local = datetime(now_local.year, now_local.month, now_local.day)

    is_today = day_local.date() == now_local.date()
    ref_local = now_local if is_today else (day_local + timedelta(hours=23, minutes=59))
    shift_info = shift_srv.get_shift_info(ref_local)

    shift_start = shift_info["start"]
    shift_end = shift_info["end"]
    colacion_start = shift_info["colacion_start"]
    colacion_end = shift_info["colacion_end"]

    if not is_today:
        delta_days = (day_local.date() - shift_start.date()).days
        if delta_days != 0:
            shift_start = shift_start + timedelta(days=delta_days)
            shift_end = shift_end + timedelta(days=delta_days)
            colacion_start = colacion_start + timedelta(days=delta_days)
            colacion_end = colacion_end + timedelta(days=delta_days)

    effective_end = min(now_local, shift_end) if is_today else shift_end

    utc_start = shift_start + timedelta(hours=UTC_OFFSET_HOURS)
    utc_end = effective_end + timedelta(hours=UTC_OFFSET_HOURS)
    colacion_start_utc = colacion_start + timedelta(hours=UTC_OFFSET_HOURS)
    colacion_end_utc = colacion_end + timedelta(hours=UTC_OFFSET_HOURS)

    shift_date = (fecha or shift_start.strftime("%Y-%m-%d"))
    shift_name = str(shift_info.get("name") or "Turno")
    shift_signature = f"{shift_date}_{shift_name.replace(' ', '_')}_{shift_start.strftime('%H%M')}_{shift_end.strftime('%H%M')}"

    return {
        "shift_info": shift_info,
        "shift_date": shift_date,
        "shift_name": shift_name,
        "shift_signature": shift_signature,
        "is_today": is_today,
        "shift_start": shift_start,
        "shift_end": shift_end,
        "effective_end": effective_end,
        "colacion_start": colacion_start,
        "colacion_end": colacion_end,
        "utc_start": utc_start,
        "utc_end": utc_end,
        "colacion_start_utc": colacion_start_utc,
        "colacion_end_utc": colacion_end_utc,
    }

def _get_program_for_local_ts(local_ts: datetime, program_items: list, potential_table: dict) -> dict:
    item = speed_srv._get_active_consumo_item_at_local_time(local_ts, program_items, potential_table)
    if not item:
        return {
            "program_id": None,
            "program_name": None,
            "escuadria_cepilladora": None,
            "escuadria_sorter": None,
        }
    return {
        "program_id": item.get("id"),
        "program_name": item.get("nombre"),
        "escuadria_cepilladora": item.get("escuadria_cepilladora"),
        "escuadria_sorter": item.get("escuadria_sorter"),
    }

def get_dead_time_stats(utc_start: datetime, utc_end: datetime) -> dict:
    stats = {
        "events_total": 0,
        "events_fault": 0,
        "events_manual": 0,
        "total_minutes": 0.0,
        "fault_minutes": 0.0,
        "manual_minutes": 0.0,
        "wood_shortage_minutes": 0.0,
        "wood_shortage_events": 0,
    }
    if mongo.db is None:
        return stats

    cursor = mongo.db.dead_times.find(
        {"timestamp": {"$gte": utc_start, "$lte": utc_end}},
        {"_id": 0, "type": 1, "reason": 1, "duration": 1},
    )
    for event in cursor:
        stats["events_total"] += 1

        duration_sec = max(0.0, sensors_ind.safe_float(event.get("duration")))
        duration_min = duration_sec / 60.0
        stats["total_minutes"] += duration_min

        event_type = int(sensors_ind.safe_float(event.get("type")))
        if event_type == 2:
            stats["events_manual"] += 1
            stats["manual_minutes"] += duration_min
        else:
            stats["events_fault"] += 1
            stats["fault_minutes"] += duration_min

    return stats

def get_empty_line_stats(piece_timestamps: list, target_lpm: float, utc_start: datetime = None, utc_end: datetime = None, colacion_start: datetime = None, colacion_end: datetime = None) -> dict:
    real_gap_threshold_seconds = 3.0
    severe_gap_threshold_seconds = 5.0
    critical_gap_threshold_seconds = 10.0
    stats = {
        "wood_shortage_minutes": 0.0,
        "wood_shortage_events": 0,
        "micro_gap_minutes": 0.0,
        "micro_gap_events": 0,
        "gap_events_ge_3s": 0,
        "gap_events_ge_5s": 0,
        "gap_events_ge_10s": 0,
        "nominal_gap_seconds": 0.0,
        "real_gap_threshold_seconds": real_gap_threshold_seconds,
        "top_empty_gaps": [],
        "last_effective_piece_at": None,
    }
    if not piece_timestamps:
        return stats

    stats["last_effective_piece_at"] = piece_timestamps[-1].isoformat()
    if len(piece_timestamps) < 2:
        return stats

    excluded_periods = []
    if colacion_start and colacion_end:
        excluded_periods.append((colacion_start, colacion_end))
    
    if mongo.db and utc_start and utc_end:
        try:
            cursor = mongo.db.line_infos.find(
                {
                    "timestamp": {"$gte": utc_start, "$lte": utc_end},
                    "type": {"$in": [1, 2]}
                },
                {"timestamp": 1}
            )
            stop_times = [doc.get("timestamp") for doc in cursor if doc.get("timestamp")]
            for stop_time in stop_times:
                excluded_periods.append((
                    stop_time - timedelta(seconds=2),
                    stop_time + timedelta(seconds=5)
                ))
        except Exception:
            pass

    def is_in_excluded_period(timestamp):
        for period_start, period_end in excluded_periods:
            if period_start <= timestamp <= period_end:
                return True
        return False

    nominal_gap_seconds = 60.0 / target_lpm if target_lpm and target_lpm > 0 else 0.45
    nominal_gap_seconds = min(max(nominal_gap_seconds, 0.1), 2.0)

    shortage_seconds = 0.0
    shortage_events = 0
    micro_gap_seconds = 0.0
    micro_gap_events = 0
    top_gaps = []

    for prev_ts, next_ts in zip(piece_timestamps, piece_timestamps[1:]):
        if is_in_excluded_period(prev_ts) or is_in_excluded_period(next_ts):
            continue
            
        gap_seconds = max(0.0, (next_ts - prev_ts).total_seconds())
        excess_seconds = max(0.0, gap_seconds - nominal_gap_seconds)
        if excess_seconds <= 0:
            continue

        gap_type = "micro"
        if gap_seconds >= real_gap_threshold_seconds:
            shortage_seconds += excess_seconds
            shortage_events += 1
            gap_type = "real"
            stats["gap_events_ge_3s"] += 1
        else:
            micro_gap_seconds += excess_seconds
            micro_gap_events += 1

        if gap_seconds >= severe_gap_threshold_seconds:
            stats["gap_events_ge_5s"] += 1
        if gap_seconds >= critical_gap_threshold_seconds:
            stats["gap_events_ge_10s"] += 1

        top_gaps.append({
            "start": prev_ts.isoformat(),
            "end": next_ts.isoformat(),
            "gap_seconds": gap_seconds,
            "empty_seconds": excess_seconds,
            "type": gap_type,
        })

    stats["wood_shortage_minutes"] = shortage_seconds / 60.0
    stats["wood_shortage_events"] = shortage_events
    stats["micro_gap_minutes"] = micro_gap_seconds / 60.0
    stats["micro_gap_events"] = micro_gap_events
    stats["nominal_gap_seconds"] = nominal_gap_seconds
    stats["top_empty_gaps"] = sorted(top_gaps, key=lambda item: item["gap_seconds"], reverse=True)[:10]
    return stats

# --- Endpoints ---

@router.post("/api/indicadores/shift-history/archive")
async def archive_indicadores_shift_history(request: Request):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"error": "Payload inválido"})
        res = shift_srv.archive_shift_indicators(payload)
        return res
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"No se pudo archivar el turno: {str(e)}"})

@router.get("/api/indicadores/shift-history")
def list_indicadores_shift_history(limit: int = 50):
    safe_limit = max(1, min(limit, 500))
    items = sqlite_repo.get_indicadores_shift_history(safe_limit)
    return {"status": "ok", "items": items}

@router.get("/api/indicadores/shift-history/latest")
def get_latest_indicadores_shift_history(shift_signature: str = ""):
    signature = str(shift_signature or "").strip()
    if not signature:
        return JSONResponse(status_code=400, content={"error": "shift_signature es requerido"})

    payload_dict = sqlite_repo.get_latest_indicadores_shift_history(signature)
    if payload_dict is None:
        return JSONResponse(status_code=404, content={"error": "No hay historial para esa firma de turno"})

    payload = None
    if payload_dict.get("payload_json"):
        try:
            payload = json.loads(payload_dict["payload_json"])
        except Exception:
            pass

    return {
        "status": "ok",
        "item": payload_dict,
        "payload": payload,
    }

@router.get("/api/turnos/tabla")
def get_turnos_tabla(fecha: str = None, bucket_minutes: int = 10, limit: int = 200):
    VALID_BUCKETS = {1, 10, 30, 60}
    if bucket_minutes not in VALID_BUCKETS:
        return JSONResponse(status_code=400, content={"error": f"bucket_minutes debe ser uno de {sorted(VALID_BUCKETS)}"})

    if fecha is not None:
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "fecha debe tener formato YYYY-MM-DD"})

    safe_limit = max(1, min(limit, 500))

    sqlite_core.init_indicadores_history_db()
    sqlite_core.init_speed_history_db()

    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        indicadores_query = (
            """
            SELECT id, shift_signature, shift_date, shift_name, shift_start, shift_end,
                   colacion, supervisor, operador, total_programs, total_rows,
                   total_pieces, archived_at, source, payload_json
            FROM indicadores_shift_history
            """
        )
        indicadores_params = []
        if fecha:
            indicadores_query += " WHERE shift_date = ?"
            indicadores_params.append(fecha)
        indicadores_query += " ORDER BY id DESC LIMIT ?"
        indicadores_params.append(safe_limit)

        indicadores_rows = conn.execute(indicadores_query, tuple(indicadores_params)).fetchall()

        speed_query = (
            """
            SELECT shift_date, shift_name,
                   AVG(real_lpm) AS real_lpm_avg,
                   AVG(potential_lpm) AS potential_lpm_avg,
                   SUM(pieces_count) AS speed_pieces_total,
                 SUM(bmw_pieces_count) AS bmw_pieces_total,
                 SUM(bmr_pieces_count) AS bmr_pieces_total,
                 AVG(lug_fill_percent) AS lug_fill_percent_avg,
                   SUM(expected_pieces) AS expected_total,
                   MAX(created_at) AS speed_archived_at
            FROM speed_bucket_history
            WHERE bucket_minutes = ?
            """
        )
        speed_params = [bucket_minutes]
        if fecha:
            speed_query += " AND shift_date = ?"
            speed_params.append(fecha)
        speed_query += " GROUP BY shift_date, shift_name"

        speed_rows = conn.execute(speed_query, tuple(speed_params)).fetchall()
        speed_map = {
            (str(r["shift_date"] or ""), str(r["shift_name"] or "")): dict(r)
            for r in speed_rows
        }

        items = []
        for row in indicadores_rows:
            shift_date = str(row["shift_date"] or "")
            shift_name = str(row["shift_name"] or "")
            payload = {}
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except Exception:
                payload = {}

            shift_payload = payload.get("shift") if isinstance(payload.get("shift"), dict) else {}
            jornada = str(shift_payload.get("jornada") or "")
            start_hhmm = str(row["shift_start"] or "")[:5]
            end_hhmm = str(row["shift_end"] or "")[:5]
            minutos = shift_srv._minutes_between_hhmm(start_hhmm, end_hhmm)

            speed = speed_map.get((shift_date, shift_name), {})
            real_avg = round(sensors_ind.safe_float(speed.get("real_lpm_avg")), 2)
            pot_avg = round(sensors_ind.safe_float(speed.get("potential_lpm_avg")), 2)
            cumplimiento = round((real_avg / pot_avg * 100.0), 2) if pot_avg > 0 else 0.0

            items.append({
                "history_id": row["id"],
                "shift_signature": row["shift_signature"],
                "fecha": shift_date,
                "turno": shift_name,
                "jornada": jornada,
                "supervisor": row["supervisor"] or "",
                "operador": row["operador"] or "",
                "hora_inicio": row["shift_start"] or "",
                "hora_termino": row["shift_end"] or "",
                "colacion": row["colacion"] or "",
                "minutos": minutos,
                "programas": int(row["total_programs"] or 0),
                "filas": int(row["total_rows"] or 0),
                "piezas": int(row["total_pieces"] or 0),
                "vel_real_lpm": real_avg,
                "vel_potencial_lpm": pot_avg,
                "cumplimiento_percent": cumplimiento,
                "bmw_pieces_total": int(sensors_ind.safe_float(speed.get("bmw_pieces_total"))),
                "bmr_pieces_total": int(sensors_ind.safe_float(speed.get("bmr_pieces_total"))),
                "lug_fill_percent": round(sensors_ind.safe_float(speed.get("lug_fill_percent_avg")), 2),
                "expected_pieces": round(sensors_ind.safe_float(speed.get("expected_total")), 1),
                "bucket_minutes": bucket_minutes,
                "archived_at": row["archived_at"],
                "source": row["source"] or "",
                "has_speed_data": bool(speed),
            })

        return {
            "status": "ok",
            "fecha": fecha,
            "bucket_minutes": bucket_minutes,
            "count": len(items),
            "items": items,
        }
    finally:
        conn.close()

@router.get("/api/turnos/tabla/{history_id}/detail")
def get_turno_tabla_detail(history_id: int, bucket_minutes: int = 10):
    VALID_BUCKETS = {1, 10, 30, 60}
    if bucket_minutes not in VALID_BUCKETS:
        return JSONResponse(status_code=400, content={"error": f"bucket_minutes debe ser uno de {sorted(VALID_BUCKETS)}"})

    sqlite_core.init_indicadores_history_db()
    sqlite_core.init_speed_history_db()

    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """
            SELECT id, shift_signature, shift_date, shift_name, shift_start, shift_end,
                   colacion, supervisor, operador, total_programs, total_rows,
                   total_pieces, archived_at, source, payload_json
            FROM indicadores_shift_history
            WHERE id = ?
            """,
            (history_id,),
        ).fetchone()

        if row is None:
            return JSONResponse(status_code=404, content={"error": "Turno histórico no encontrado"})

        payload = {}
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except Exception:
            payload = {}

        speed_rows = conn.execute(
            """
            SELECT bucket_start, bucket_end, program_id, program_name,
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
            (str(row["shift_date"] or ""), str(row["shift_name"] or ""), bucket_minutes),
        ).fetchall()

        speed_items = []
        for s in speed_rows:
            item = dict(s)
            item["label"] = str(item.get("bucket_start") or "")[11:16] if item.get("bucket_start") else ""
            speed_items.append(item)

        real_vals = [sensors_ind.safe_float(i.get("real_lpm")) for i in speed_items if sensors_ind.safe_float(i.get("real_lpm")) > 0]
        pot_vals = [sensors_ind.safe_float(i.get("potential_lpm")) for i in speed_items if sensors_ind.safe_float(i.get("potential_lpm")) > 0]
        real_avg = round(sum(real_vals) / len(real_vals), 2) if real_vals else 0.0
        pot_avg = round(sum(pot_vals) / len(pot_vals), 2) if pot_vals else 0.0
        bmw_total = int(sum(int(i.get("bmw_pieces_count") or 0) for i in speed_items))
        bmr_total = int(sum(int(i.get("bmr_pieces_count") or 0) for i in speed_items))
        lug_fill_percent = round((bmw_total / bmr_total * 100.0), 2) if bmr_total > 0 else 0.0
        product_mix = sqlite_repo.get_speed_shift_product_history(str(row["shift_date"] or ""), str(row["shift_name"] or ""))

        return {
            "status": "ok",
            "turno": {
                "history_id": row["id"],
                "shift_signature": row["shift_signature"],
                "fecha": row["shift_date"],
                "turno": row["shift_name"],
                "hora_inicio": row["shift_start"],
                "hora_termino": row["shift_end"],
                "colacion": row["colacion"],
                "supervisor": row["supervisor"],
                "operador": row["operador"],
                "total_programs": int(row["total_programs"] or 0),
                "total_rows": int(row["total_rows"] or 0),
                "total_pieces": int(row["total_pieces"] or 0),
                "archived_at": row["archived_at"],
                "source": row["source"] or "",
            },
            "speed_summary": {
                "bucket_minutes": bucket_minutes,
                "real_lpm_avg": real_avg,
                "potential_lpm_avg": pot_avg,
                "cumplimiento_percent": round((real_avg / pot_avg * 100.0), 2) if pot_avg > 0 else 0.0,
                "pieces_total": int(sum(int(i.get("pieces_count") or 0) for i in speed_items)),
                "expected_total": round(sum(sensors_ind.safe_float(i.get("expected_pieces") or 0) for i in speed_items), 1),
                "bmw_pieces_total": bmw_total,
                "bmr_pieces_total": bmr_total,
                "lug_fill_percent": lug_fill_percent,
            },
            "speed_items": speed_items,
            "speed_product_mix": product_mix,
            "indicadores_payload": payload,
        }
    finally:
        conn.close()

@router.get("/api/turno/dead-times-auto")
def get_turno_dead_times_auto(fecha: str = None, limit: int = 600):
    if fecha is not None:
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "fecha debe tener formato YYYY-MM-DD"})

    safe_limit = max(50, min(limit, 5000))

    window = _resolve_shift_window_for_fecha(fecha)
    shift_date = window["shift_date"]
    shift_name = window["shift_name"]
    shift_signature = window["shift_signature"]
    utc_start = window["utc_start"]
    utc_end = window["utc_end"]
    colacion_start_utc = window["colacion_start_utc"]
    colacion_end_utc = window["colacion_end_utc"]

    if mongo.db is None:
        return {
            "status": "ok",
            "degraded_mode": True,
            "shift": {
                "shift_signature": shift_signature,
                "shift_date": shift_date,
                "shift_name": shift_name,
                "start": window["shift_start"].isoformat(),
                "end": window["shift_end"].isoformat(),
                "effective_end": window["effective_end"].isoformat(),
            },
            "summary": {
                "events_total": 0,
                "events_fault": 0,
                "events_manual": 0,
                "events_sin_madera": 0,
                "minutes_total": 0.0,
                "minutes_fault": 0.0,
                "minutes_manual": 0.0,
                "minutes_sin_madera": 0.0,
            },
            "items": [],
        }

    program = json_repo.load_consumo_program_raw()
    potential_table = sensors_ind.load_escuadria_potential_table()
    program_items = [i for i in (program.get("items") or []) if i.get("activo", True)]

    events = []
    excluded_periods = [(colacion_start_utc, colacion_end_utc)]

    dead_cursor = mongo.db.dead_times.find(
        {"timestamp": {"$gte": utc_start, "$lte": utc_end}},
        {"_id": 0, "timestamp": 1, "duration": 1, "type": 1, "reason": 1},
    ).sort("timestamp", 1)

    dead_idx = 0
    for ev in dead_cursor:
        ts_utc = ev.get("timestamp")
        duration_sec = max(0.0, sensors_ind.safe_float(ev.get("duration") or 0.0))
        if not isinstance(ts_utc, datetime) or duration_sec <= 0:
            continue

        end_utc = ts_utc + timedelta(seconds=duration_sec)
        start_utc = max(ts_utc, utc_start)
        end_utc = min(end_utc, utc_end)
        if end_utc <= start_utc:
            continue

        dead_idx += 1
        excluded_periods.append((start_utc, end_utc))

        start_local = start_utc - timedelta(hours=UTC_OFFSET_HOURS)
        end_local = end_utc - timedelta(hours=UTC_OFFSET_HOURS)
        program_ref = _get_program_for_local_ts(start_local, program_items, potential_table)

        ev_type_num = int(sensors_ind.safe_float(ev.get("type") or 0))
        ev_type = "manual" if ev_type_num == 2 else "falla"

        events.append({
            "event_id": f"dead_{dead_idx}",
            "source": "mongo_dead_times",
            "event_type": ev_type,
            "reason": str(ev.get("reason") or ""),
            "shift_signature": shift_signature,
            "shift_date": shift_date,
            "shift_name": shift_name,
            "start": start_local.isoformat(),
            "end": end_local.isoformat(),
            "minutes": round((end_utc - start_utc).total_seconds() / 60.0, 2),
            **program_ref,
        })

    pieces_cursor = mongo.db.datalogger_products.find(
        {
            "created_at": {"$gte": utc_start, "$lte": utc_end},
            "reject": {"$ne": True},
            "stop": {"$ne": True},
        },
        {"_id": 0, "created_at": 1},
    ).sort("created_at", 1)
    piece_ts = [d.get("created_at") for d in pieces_cursor if isinstance(d.get("created_at"), datetime)]

    active_p = speed_srv.get_active_consumo_program(window["effective_end"], potential_table)
    target_lpm = max(1.0, sensors_ind.safe_float(active_p.get("potencial_mix_lpm") if active_p else 140.0))
    nominal_gap_seconds = min(max(60.0 / target_lpm, 0.1), 2.0)
    real_gap_threshold_seconds = 3.0

    def overlaps_excluded(a_start: datetime, a_end: datetime) -> bool:
        for p_start, p_end in excluded_periods:
            if p_end <= a_start or p_start >= a_end:
                continue
            return True
        return False

    shortage_idx = 0
    for prev_utc, next_utc in zip(piece_ts, piece_ts[1:]):
        if not isinstance(prev_utc, datetime) or not isinstance(next_utc, datetime):
            continue
        if next_utc <= prev_utc:
            continue
        if overlaps_excluded(prev_utc, next_utc):
            continue

        gap_seconds = max(0.0, (next_utc - prev_utc).total_seconds())
        if gap_seconds < real_gap_threshold_seconds:
            continue

        shortage_idx += 1
        start_local = prev_utc - timedelta(hours=UTC_OFFSET_HOURS)
        end_local = next_utc - timedelta(hours=UTC_OFFSET_HOURS)
        program_ref = _get_program_for_local_ts(start_local, program_items, potential_table)

        events.append({
            "event_id": f"sin_madera_{shortage_idx}",
            "source": "empty_line_gap",
            "event_type": "sin_madera",
            "reason": "Brecha sin piezas válidas",
            "shift_signature": shift_signature,
            "shift_date": shift_date,
            "shift_name": shift_name,
            "start": start_local.isoformat(),
            "end": end_local.isoformat(),
            "minutes": round(gap_seconds / 60.0, 2),
            "gap_seconds": round(gap_seconds, 2),
            "nominal_gap_seconds": round(nominal_gap_seconds, 2),
            **program_ref,
        })

    events.sort(key=lambda x: x.get("start") or "")
    events = events[:safe_limit]

    sum_fault = sum(sensors_ind.safe_float(e.get("minutes")) for e in events if e.get("event_type") == "falla")
    sum_manual = sum(sensors_ind.safe_float(e.get("minutes")) for e in events if e.get("event_type") == "manual")
    sum_empty = sum(sensors_ind.safe_float(e.get("minutes")) for e in events if e.get("event_type") == "sin_madera")

    return {
        "status": "ok",
        "degraded_mode": False,
        "shift": {
            "shift_signature": shift_signature,
            "shift_date": shift_date,
            "shift_name": shift_name,
            "start": window["shift_start"].isoformat(),
            "end": window["shift_end"].isoformat(),
            "effective_end": window["effective_end"].isoformat(),
            "colacion_start": window["colacion_start"].isoformat(),
            "colacion_end": window["colacion_end"].isoformat(),
        },
        "summary": {
            "events_total": len(events),
            "events_fault": len([e for e in events if e.get("event_type") == "falla"]),
            "events_manual": len([e for e in events if e.get("event_type") == "manual"]),
            "events_sin_madera": len([e for e in events if e.get("event_type") == "sin_madera"]),
            "minutes_total": round(sum_fault + sum_manual + sum_empty, 2),
            "minutes_fault": round(sum_fault, 2),
            "minutes_manual": round(sum_manual, 2),
            "minutes_sin_madera": round(sum_empty, 2),
        },
        "items": events,
    }

@router.get("/api/turno/lotes-evacuados")
def get_turno_lotes_evacuados(fecha: str = None, limit: int = 300):
    if fecha is not None:
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "fecha debe tener formato YYYY-MM-DD"})

    safe_limit = max(10, min(limit, 2000))
    window = _resolve_shift_window_for_fecha(fecha)
    shift_date = window["shift_date"]
    shift_name = window["shift_name"]
    shift_signature = window["shift_signature"]
    utc_start = window["utc_start"]
    utc_end = window["utc_end"]

    if mongo.db is None:
        return {
            "status": "ok",
            "degraded_mode": True,
            "shift": {
                "shift_signature": shift_signature,
                "shift_date": shift_date,
                "shift_name": shift_name,
                "start": window["shift_start"].isoformat(),
                "end": window["shift_end"].isoformat(),
            },
            "summary": {
                "total_lotes": 0,
                "stacker_1_lotes": 0,
                "stacker_2_lotes": 0,
                "total_pieces": 0,
            },
            "items": [],
        }

    program = json_repo.load_consumo_program_raw()
    potential_table = sensors_ind.load_escuadria_potential_table()
    program_items = [i for i in (program.get("items") or []) if i.get("activo", True)]

    pipeline = [
        {"$match": {
            "created_at": {"$gte": utc_start, "$lte": utc_end},
            "package_id": {"$gt": 0},
            "reject": {"$ne": True},
        }},
        {"$sort": {"created_at": 1}},
        {"$group": {
            "_id": "$package_id",
            "pieces": {"$sum": 1},
            "last_dt": {"$last": "$created_at"},
            "last_bin": {"$last": "$bin_id"},
            "has_evacuate": {"$max": "$evacuate"},
        }},
        {"$sort": {"last_dt": -1}},
        {"$limit": safe_limit * 4},
    ]
    grouped = list(mongo.db.datalogger_products.aggregate(pipeline, allowDiskUse=True))

    active_pkg_ids = set()
    for d in mongo.db.bin_statuses.find({}, {"package_id": 1}):
        pid = d.get("package_id")
        if pid and pid > 0:
            active_pkg_ids.add(pid)

    items = []
    for row in grouped:
        package_id = row.get("_id")
        if package_id in active_pkg_ids:
            continue

        bin_id = int(sensors_ind.safe_float(row.get("last_bin") or 0))
        stacker = None
        if 1 <= bin_id <= 30:
            stacker = "stacker_1"
        elif bin_id == 33:
            stacker = "stacker_2"
        else:
            continue

        last_dt_utc = row.get("last_dt")
        if not isinstance(last_dt_utc, datetime):
            continue

        ts_local = last_dt_utc - timedelta(hours=UTC_OFFSET_HOURS)
        program_ref = _get_program_for_local_ts(ts_local, program_items, potential_table)
        items.append({
            "shift_signature": shift_signature,
            "shift_date": shift_date,
            "shift_name": shift_name,
            "package_id": package_id,
            "stacker": stacker,
            "bin_id": bin_id,
            "timestamp": ts_local.isoformat(),
            "pieces_total": int(sensors_ind.safe_float(row.get("pieces") or 0)),
            "discharge_type": "auto" if row.get("has_evacuate") is True else "manual",
            **program_ref,
        })

    items.sort(key=lambda x: x.get("timestamp") or "", reverse=True)
    items = items[:safe_limit]

    return {
        "status": "ok",
        "degraded_mode": False,
        "shift": {
            "shift_signature": shift_signature,
            "shift_date": shift_date,
            "shift_name": shift_name,
            "start": window["shift_start"].isoformat(),
            "end": window["shift_end"].isoformat(),
            "effective_end": window["effective_end"].isoformat(),
        },
        "summary": {
            "total_lotes": len(items),
            "stacker_1_lotes": len([i for i in items if i.get("stacker") == "stacker_1"]),
            "stacker_2_lotes": len([i for i in items if i.get("stacker") == "stacker_2"]),
            "total_pieces": int(sum(int(i.get("pieces_total") or 0) for i in items)),
        },
        "items": items,
    }

@router.get("/api/turns")
def get_turns(limit: int = 15, include_active: bool = False):
    safe_limit = max(1, min(limit, 100))
    
    # 1. Fetch MES turns from SQLite
    statuses = ["CLOSED", "ARCHIVED"]
    if include_active:
        statuses.append("ACTIVE")
        
    import sqlite3
    from core.config import INDICADORES_HISTORY_DB_FILE
    
    mes_turns = []
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        query = f"""
            SELECT id, nombre, status, start_time, end_time, supervisor, operador, jornada, observaciones_inicio, observaciones_cierre
            FROM shift_instances
            WHERE status IN ({','.join(['?']*len(statuses))})
            ORDER BY id DESC
            LIMIT ?
        """
        params = statuses + [safe_limit]
        rows = conn.execute(query, params).fetchall()
        for r in rows:
            row_dict = dict(r)
            mes_turns.append({
                "_id": f"mes_{row_dict['id']}",
                "turn": row_dict["nombre"],
                "start": row_dict["start_time"],
                "end": row_dict["end_time"] or "EN CURSO" if row_dict["status"] == "ACTIVE" else row_dict["end_time"],
                "user_id": row_dict["supervisor"],
                "operador": row_dict["operador"],
                "jornada": row_dict["jornada"],
                "observaciones_inicio": row_dict["observaciones_inicio"],
                "observaciones_cierre": row_dict["observaciones_cierre"],
                "status": row_dict["status"],
                "source": "sqlite"
            })
    except Exception:
        pass
    finally:
        conn.close()

    # 2. Fetch legacy turns from MongoDB if available
    legacy_turns = []
    if mongo.db is not None:
        try:
            cursor = mongo.db.turns.find().sort("_id", -1).limit(safe_limit)
            for t in cursor:
                t['_id'] = str(t['_id'])
                for key in ['start', 'end']:
                    if isinstance(t.get(key), datetime):
                        t[key] = t[key].isoformat()
                legacy_turns.append({
                    "_id": t['_id'],
                    "turn": t.get("turn"),
                    "start": t.get("start"),
                    "end": t.get("end"),
                    "user_id": t.get("user_id"),
                    "source": "mongodb"
                })
        except Exception:
            pass

    # Combine and sort descending by start date
    all_turns = mes_turns + legacy_turns
    all_turns.sort(key=lambda x: x.get("start") or "", reverse=True)
    return all_turns[:safe_limit]

@router.get("/api/turns/{turn_id}/summary")
def get_turn_summary(turn_id: str):
    try:
        if not turn_id:
            return JSONResponse(status_code=400, content={"error": "Invalid Turn ID format"})

        if turn_id.startswith("mes_"):
            try:
                mes_id = int(turn_id.split("_")[1])
            except (ValueError, IndexError):
                return JSONResponse(status_code=400, content={"error": "Invalid Turn ID format"})

            # Query SQLite shift_instances
            import sqlite3
            from core.config import INDICADORES_HISTORY_DB_FILE
            conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
            conn.row_factory = sqlite3.Row
            try:
                row = conn.execute(
                    "SELECT * FROM shift_instances WHERE id = ?",
                    (mes_id,)
                ).fetchone()
                if not row:
                    return JSONResponse(status_code=404, content={"error": "Turn not found"})
                
                shift = dict(row)
            finally:
                conn.close()

            start_time_str = shift.get("start_time")
            if not start_time_str:
                return JSONResponse(status_code=500, content={"error": "Turn has invalid start date"})
                
            end_time_str = shift.get("end_time")
            start_dt = datetime.fromisoformat(start_time_str)
            end_dt = datetime.fromisoformat(end_time_str) if end_time_str else datetime.now()

            # Load metrics from indicators history if archived
            metrics = {
                "total_pieces": 0,
                "reject_count": 0,
                "reject_percent": 0.0,
                "vol_production_m3": 0.0,
                "ppm": 0.0,
                "duration_min": max(1, int((end_dt - start_dt).total_seconds() / 60)),
                "yield_percent": 0.0,
                "accepted_pieces": 0,
                "staker2_pieces": 0,
                "staker2_usage_percent": 0.0,
                "stacker2_pieces": 0,
                "stacker2_usage_percent": 0.0
            }

            conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
            conn.row_factory = sqlite3.Row
            try:
                ind_row = conn.execute(
                    "SELECT payload_json FROM indicadores_shift_history WHERE shift_signature = ? ORDER BY id DESC LIMIT 1",
                    (shift["shift_signature"],)
                ).fetchone()
                if ind_row:
                    try:
                        payload = json.loads(ind_row["payload_json"])
                        if payload.get("summary_cache") and "metrics" in payload["summary_cache"]:
                            cached_m = payload["summary_cache"]["metrics"]
                            for key in metrics:
                                if key in cached_m:
                                    metrics[key] = cached_m[key]
                        else:
                            total_p = 0
                            for r in payload.get("rows", []):
                                try:
                                    total_p += int(float(r.get("piezas") or 0))
                                except:
                                    pass
                            metrics["total_pieces"] = total_p
                            metrics["accepted_pieces"] = total_p
                    except Exception:
                        pass
            finally:
                conn.close()

            turn_info = {
                "name": shift.get("nombre"),
                "operator": str(shift.get("operador") or "N/A"),
                "supervisor": str(shift.get("supervisor") or "N/A"),
                "jornada": shift.get("jornada"),
                "observaciones_inicio": shift.get("observaciones_inicio"),
                "observaciones_cierre": shift.get("observaciones_cierre"),
                "status": shift.get("status"),
                "start": start_dt.isoformat(),
                "end": end_time_str if end_time_str else "EN CURSO"
            }

            return {
                "turn_info": turn_info,
                "metrics": metrics
            }

        # MongoDB Legacy Mode
        if mongo.db is None:
            return JSONResponse(status_code=503, content={"error": "Database unavailable"})

        try:
            turn_oid = ObjectId(turn_id)
        except InvalidId:
            return JSONResponse(status_code=400, content={"error": "Invalid Turn ID format"})

        turn = mongo.db.turns.find_one({"_id": turn_oid})
        if not turn:
            return JSONResponse(status_code=404, content={"error": "Turn not found"})
        
        start_dt = turn.get('start')
        if not isinstance(start_dt, datetime):
            return JSONResponse(status_code=500, content={"error": "Turn has invalid start date"})

        end_dt = turn.get('end') or datetime.now()
        
        query = {"created_at": {"$gte": start_dt, "$lte": end_dt}}
        pieces = list(mongo.db.datalogger_products.find(query))
        
        total_pzas = len(pieces)
        rejects_pzas = len([p for p in pieces if p.get('reject') is True])
        duration_min = max(1.0, (end_dt - start_dt).total_seconds() / 60.0)
        
        # Load catalog
        products_raw = mongo_repo.get_all_products()
        catalog = {str(p['_id']): p for p in products_raw}
        
        vol_prod = 0.0
        for p in pieces:
            if not p.get('reject'):
                p_obj = p.get('product') or {}
                prod_meta = catalog.get(str(p.get('product_id')), {})

                w = (
                    p_obj.get('width_nominal')
                    or sensors_ind.safe_float((p_obj.get('width') or {}).get('nominal'))
                    or prod_meta.get('width_nominal')
                    or sensors_ind.safe_float((prod_meta.get('width') or {}).get('nominal'))
                )
                t = (
                    p_obj.get('thickness_nominal')
                    or sensors_ind.safe_float((p_obj.get('thickness') or {}).get('nominal'))
                    or prod_meta.get('thickness_nominal')
                    or sensors_ind.safe_float((prod_meta.get('thickness') or {}).get('nominal'))
                )
                l = sensors_ind.extract_length(p)
                vol_prod += (sensors_ind.safe_float(w) * sensors_ind.safe_float(t) * sensors_ind.safe_float(l)) / 1000000000.0

        ppm = total_pzas / duration_min
        yield_rate = ((total_pzas - rejects_pzas) / total_pzas * 100) if total_pzas > 0 else 0
        accepted_pzas = max(0, total_pzas - rejects_pzas)
        staker2_pzas = len([
            p for p in pieces
            if (p.get('reject') is not True) and (sensors_ind.safe_float(p.get('bin_id')) == 33)
        ])
        staker2_usage_percent = (staker2_pzas / accepted_pzas * 100.0) if accepted_pzas > 0 else 0.0
        
        return {
            "turn_info": {
                "name": turn.get("turn"),
                "operator": str(turn.get("user_id", "N/A")),
                "start": start_dt.isoformat(),
                "end": end_dt.isoformat() if turn.get('end') else "EN CURSO"
            },
            "metrics": {
                "total_pieces": total_pzas,
                "reject_count": rejects_pzas,
                "reject_percent": round((rejects_pzas/total_pzas*100), 1) if total_pzas > 0 else 0,
                "vol_production_m3": round(vol_prod, 2),
                "ppm": round(ppm, 1),
                "duration_min": int(duration_min),
                "yield_percent": round(yield_rate, 1),
                "accepted_pieces": accepted_pzas,
                "staker2_pieces": int(staker2_pzas),
                "staker2_usage_percent": round(staker2_usage_percent, 2),
                "stacker2_pieces": int(staker2_pzas),
                "stacker2_usage_percent": round(staker2_usage_percent, 2)
            }
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.get("/api/packages/shift-history")
def get_packages_shift_history(limit: int = 200, mode: str = "auto"):
    try:
        if mongo.db is None:
            if mongo.DEMO_MODE:
                import services.simulation_service as sim_srv
                return json_response(sim_srv.get_offline_sim_snapshot(limit=limit, mode=mode).get("packages_history"))
            return JSONResponse(status_code=503, content={"error": "Database unavailable"})

        safe_limit = max(1, min(limit, 500))
        mode_normalized = str(mode or "auto").strip().lower()
        if mode_normalized not in {"auto", "shift", "historical"}:
            mode_normalized = "auto"

        now = datetime.now()
        shift_info = shift_srv.get_shift_info(now)

        shift_start = shift_info["start"]
        shift_end = shift_info["end"]
        calc_end = min(now, shift_end)

        source_offset_hours = UTC_OFFSET_HOURS
        try:
            latest_product = mongo.db.datalogger_products.find_one(sort=[("created_at", -1)])
            latest_created = (latest_product or {}).get("created_at")
            if isinstance(latest_created, datetime):
                inferred = int(round((latest_created - now).total_seconds() / 3600.0))
                if 0 <= inferred <= 8:
                    source_offset_hours = inferred
        except Exception:
            pass

        utc_start = shift_start + timedelta(hours=source_offset_hours)
        utc_end = calc_end + timedelta(hours=source_offset_hours)

        def to_local_iso(value):
            dt = value
            if isinstance(dt, (int, float)):
                dt = datetime.fromtimestamp(float(dt) / 1000.0)
            if isinstance(dt, datetime):
                return (dt - timedelta(hours=source_offset_hours)).isoformat()
            return None

        def product_display_name(doc):
            p_obj = doc.get("product") or {}
            l_obj = doc.get("length") or {}
            p_name = p_obj.get("name")
            l_name = l_obj.get("name")
            if p_name and l_name:
                return f"{p_name} {l_name}"
            if p_name:
                return str(p_name)
            return "Sin nombre"

        def normalize_classification(name_value=None, bin_id=None):
            txt = str(name_value or "").upper()
            if "RECHAZO" in txt or "RECH" in txt or "REJ" in txt:
                return "Rechazo"
            if " COL " in f" {txt} " or txt.startswith("COL"):
                return "COL"
            if bin_id == 31:
                return "Rechazo"
            if bin_id == 32:
                return "COL"
            return "Normal"

        def extract_grade_label(doc):
            p_obj = doc.get("product") or {}
            grade_name = (p_obj.get("grade") or {}).get("name")
            if grade_name not in (None, "", "x", "X"):
                return str(grade_name)

            sensors = doc.get("sensors") or {}
            g_mark = sensors.get("grading_sensor", {}).get("mark_id")
            if g_mark is not None:
                mapped = sensors_ind.grade_map.get(str(g_mark))
                if mapped not in (None, "", "x", "X"):
                    return str(mapped)
            return "-"

        def build_rows_from_packages_docs(cursor_docs):
            rows_local = []
            total_local = 0
            for doc in cursor_docs:
                products_detail = []
                package_pieces = 0
                for p in (doc.get("products") or []):
                    cant = int(sensors_ind.safe_float(p.get("cant")))
                    package_pieces += cant

                    pname = str(p.get("name") or (p.get("product") or {}).get("name") or "Sin nombre")
                    length_obj = p.get("length") or {}
                    length_mm = sensors_ind.safe_float(length_obj.get("nominal") or length_obj.get("value"))
                    p_grade = ((p.get("grade") or {}).get("name") or p.get("grade_name") or "-")
                    p_class = normalize_classification(pname)

                    products_detail.append({
                        "name": pname,
                        "cant": cant,
                        "length_mm": length_mm if length_mm > 0 else None,
                        "grade": str(p_grade),
                        "class": p_class,
                    })

                total_local += package_pieces
                dominant_class = "Normal"
                for d in products_detail:
                    if d.get("class") == "Rechazo":
                        dominant_class = "Rechazo"
                        break
                    if d.get("class") == "COL":
                        dominant_class = "COL"

                non_empty_grades = [str(d.get("grade")) for d in products_detail if str(d.get("grade") or "-") != "-"]
                grade_summary = "/".join(sorted(set(non_empty_grades))) if non_empty_grades else "-"

                rows_local.append({
                    "id": str(doc.get("_id")),
                    "package_id": doc.get("package_id"),
                    "serial": doc.get("serial") or "-",
                    "name": doc.get("name") or doc.get("group_name") or "Sin nombre",
                    "zone": doc.get("zone") or "-",
                    "timestamp": to_local_iso(doc.get("created_at") or doc.get("timestamp")),
                    "pieces_total": package_pieces,
                    "grade_summary": grade_summary,
                    "class_summary": dominant_class,
                    "products_detail": products_detail,
                })
            return rows_local, total_local

        def build_rows_from_shift_products(utc_s, utc_e, row_limit):
            agg_pipeline = [
                {"$match": {
                    "created_at": {"$gte": utc_s, "$lte": utc_e},
                    "package_id": {"$gt": 0},
                }},
                {"$group": {
                    "_id": "$package_id",
                    "has_evacuate": {"$max": "$evacuate"},
                    "last_dt": {"$max": "$created_at"},
                }},
                {"$sort": {"last_dt": -1}},
                {"$limit": row_limit * 3},
            ]
            agg_results = list(mongo.db.datalogger_products.aggregate(agg_pipeline, allowDiskUse=True))
            if not agg_results:
                return [], 0

            active_pkg_ids = set()
            for bin_doc in mongo.db.bin_statuses.find({}, {"package_id": 1}):
                pid = bin_doc.get("package_id")
                if pid and pid > 0:
                    active_pkg_ids.add(pid)

            pkg_discharge_type = {}
            for r in agg_results:
                pid = r["_id"]
                if pid in active_pkg_ids:
                    continue
                pkg_discharge_type[pid] = "auto" if r.get("has_evacuate") is True else "manual"

            package_ids = list(pkg_discharge_type.keys())[:row_limit]
            if not package_ids:
                return [], 0

            details_query = {
                "created_at": {"$gte": utc_s, "$lte": utc_e},
                "package_id": {"$in": package_ids},
            }
            detail_docs = mongo.db.datalogger_products.find(details_query).sort("created_at", -1)

            grouped = {}
            for doc in detail_docs:
                pkg_id = doc.get("package_id")
                if pkg_id is None:
                    continue
                if pkg_id not in grouped:
                    grouped[pkg_id] = {
                        "latest_doc": doc,
                        "pieces_total": 0,
                        "products_counter": {},
                        "products_length": {},
                        "products_grade": {},
                        "products_class": {},
                    }

                g = grouped[pkg_id]
                g["pieces_total"] += 1

                dname = product_display_name(doc)
                dgrade = extract_grade_label(doc)
                dclass = normalize_classification(dname, doc.get("bin_id"))
                dkey = f"{dname}|||{dgrade}|||{dclass}"

                g["products_counter"][dkey] = g["products_counter"].get(dkey, 0) + 1

                length_obj = doc.get("length") or {}
                length_mm = sensors_ind.safe_float(length_obj.get("nominal") or length_obj.get("value"))
                if dkey not in g["products_length"] and length_mm > 0:
                    g["products_length"][dkey] = length_mm
                g["products_grade"][dkey] = dgrade
                g["products_class"][dkey] = dclass

                doc_dt = doc.get("created_at")
                latest_dt = g["latest_doc"].get("created_at")
                if isinstance(doc_dt, datetime) and isinstance(latest_dt, datetime) and doc_dt > latest_dt:
                    g["latest_doc"] = doc

            rows_local = []
            total_local = 0
            for pkg_id in package_ids:
                g = grouped.get(pkg_id)
                if not g:
                    continue

                latest_doc = g["latest_doc"]
                products_detail = []
                for dkey, cant in sorted(g["products_counter"].items(), key=lambda x: x[1], reverse=True):
                    name = dkey.split("|||", 1)[0]
                    products_detail.append({
                        "name": name,
                        "cant": int(cant),
                        "length_mm": g["products_length"].get(dkey),
                        "grade": g["products_grade"].get(dkey, "-"),
                        "class": g["products_class"].get(dkey, "Normal"),
                    })

                main_name = products_detail[0]["name"] if products_detail else f"Paquete {pkg_id}"
                bin_id = latest_doc.get("bin_id")
                zone = f"Buzón {bin_id}" if bin_id is not None else "-"
                dominant_class = normalize_classification(main_name, bin_id)
                non_empty_grades = [str(d.get("grade")) for d in products_detail if str(d.get("grade") or "-") != "-"]
                grade_summary = "/".join(sorted(set(non_empty_grades))) if non_empty_grades else "-"

                rows_local.append({
                    "id": str(latest_doc.get("_id")),
                    "package_id": pkg_id,
                    "serial": "-",
                    "name": main_name,
                    "zone": zone,
                    "timestamp": to_local_iso(latest_doc.get("created_at") or latest_doc.get("timestamp")),
                    "pieces_total": int(g["pieces_total"]),
                    "grade_summary": grade_summary,
                    "class_summary": dominant_class,
                    "products_detail": products_detail,
                    "discharge_type": pkg_discharge_type.get(pkg_id, "auto"),
                })
                total_local += int(g["pieces_total"])

            rows_local.sort(key=lambda x: x.get("timestamp") or "", reverse=True)
            return rows_local[:row_limit], total_local

        fallback_used = False
        scope_label = "turno"

        if mode_normalized == "historical":
            history_cursor = mongo.db.datalogger_packages.find({}).sort("created_at", -1).limit(safe_limit)
            rows, total_pieces = build_rows_from_packages_docs(history_cursor)
            scope_label = "historico"
        else:
            rows, total_pieces = build_rows_from_shift_products(utc_start, utc_end, safe_limit)
            if mode_normalized == "auto" and len(rows) == 0:
                fallback_cursor = mongo.db.datalogger_packages.find({}).sort("created_at", -1).limit(safe_limit)
                rows, total_pieces = build_rows_from_packages_docs(fallback_cursor)
                fallback_used = len(rows) > 0
                if fallback_used:
                    scope_label = "historico"

        response_payload = {
            "count": len(rows),
            "total_pieces": total_pieces,
            "shift_name": shift_info.get("name"),
            "shift_start": shift_start.isoformat(),
            "shift_end": shift_end.isoformat(),
            "source_offset_hours": source_offset_hours,
            "mode": mode_normalized,
            "scope": scope_label,
            "fallback_used": fallback_used,
            "items": rows,
        }
        return json_response(response_payload)
    except Exception as e:
        if mongo.DEMO_MODE:
            import services.simulation_service as sim_srv
            return json_response(sim_srv.get_offline_sim_snapshot(limit=limit, mode=mode).get("packages_history"))
        return JSONResponse(status_code=500, content={"error": f"Internal error: {e}"})

@router.get("/api/stats/today")
def get_today_stats():
    try:
        if mongo.db is None:
            if mongo.DEMO_MODE:
                import services.simulation_service as sim_srv
                return sim_srv.get_offline_sim_snapshot().get("stats")
            return {"error": "Database unavailable"}

        now = datetime.now()
        shift_info = shift_srv.get_shift_info(now)
        shift_start = shift_info["start"]
        shift_end = shift_info["end"]
        calc_end = min(now, shift_end)

        shift_key = (
            str(shift_info.get("name")),
            shift_start.isoformat() if isinstance(shift_start, datetime) else str(shift_start),
            shift_end.isoformat() if isinstance(shift_end, datetime) else str(shift_end),
        )
        
        now_ts = time.time()
        global today_stats_cache
        if (
            today_stats_cache.get("payload") is not None
            and today_stats_cache.get("shift_key") == shift_key
            and (now_ts - float(today_stats_cache.get("ts") or 0.0)) < TODAY_STATS_CACHE_TTL_SECONDS
        ):
            return today_stats_cache.get("payload")

        utc_start = shift_start + timedelta(hours=UTC_OFFSET_HOURS)
        utc_end = calc_end + timedelta(hours=UTC_OFFSET_HOURS)

        count_total = 0
        count_rejects = 0
        count_staker2 = 0
        count_unclass_33 = 0
        vol_entrada = 0.0
        vol_salida = 0.0
        long_entrada = 0.0
        long_salida = 0.0
        escuadria_counts = {}
        escuadria_time_bounds = {}
        escuadria_events = []
        accepted_piece_specs = []
        
        piece_timestamps = []
        piece_samples = []
        piece_length_samples = []

        cursor = mongo.db.datalogger_products.find(
            {"created_at": {"$gte": utc_start, "$lte": utc_end}},
            {"_id": 0, "created_at": 1, "bin_id": 1, "reject": 1, "stop": 1, "product.width_nominal": 1, "product.thickness_nominal": 1, "product.width": 1, "product.thickness": 1, "product.name": 1, "product.product_name": 1, "product.description": 1, "measured_length": 1, "length.nominal": 1, "length.value": 1}
        ).sort("created_at", 1)

        products_raw = mongo_repo.get_all_products()
        catalog = {str(p['_id']): p for p in products_raw}

        for doc in cursor:
            count_total += 1
            is_reject = doc.get("reject") is True
            if is_reject:
                count_rejects += 1
            else:
                created_at = doc.get("created_at")
                if isinstance(created_at, datetime) and doc.get("stop") is not True:
                    piece_timestamps.append(created_at)

            b_id = str(doc.get("bin_id", ""))
            if b_id == "33":
                count_staker2 += 1
                if is_reject: count_unclass_33 += 1

            s = doc.get("sensors") or {}
            p = doc.get("product") or {}
            
            w_nom = sensors_ind.safe_float(p.get("width_nominal") or p.get("width") or s.get("width_sensor", {}).get("value"))
            t_nom = sensors_ind.safe_float(p.get("thickness_nominal") or p.get("thickness") or s.get("thickness_sensor", {}).get("value"))
            l_in = sensors_ind.safe_float(doc.get("measured_length") or s.get("length_sensor", {}).get("value"))
            
            len_obj = doc.get("length") or {}
            l_out = sensors_ind.safe_float(len_obj.get("nominal") or len_obj.get("value") or l_in)

            created_at = doc.get("created_at")
            if doc.get("stop") is not True and isinstance(created_at, datetime):
                piece_samples.append(created_at)
                if l_in > 0:
                    piece_length_samples.append((created_at, l_in))

            long_entrada += l_in
            long_salida += l_out
            
            vol_entrada += (w_nom * t_nom * l_in) / 1000000000.0
            vol_salida += (w_nom * t_nom * l_out) / 1000000000.0

            if not is_reject:
                prod_name = p.get("name") or p.get("product_name") or p.get("description")
                esc_key = sensors_ind.extract_escuadria_from_name(prod_name)
                if not esc_key:
                    esc_key = sensors_ind.normalize_escuadria_key(t_nom, w_nom)
                if esc_key:
                    escuadria_counts[esc_key] = escuadria_counts.get(esc_key, 0) + 1
                    if isinstance(created_at, datetime):
                        bounds = escuadria_time_bounds.get(esc_key)
                        if bounds is None:
                            escuadria_time_bounds[esc_key] = [created_at, created_at]
                        else:
                            if created_at < bounds[0]:
                                bounds[0] = created_at
                            if created_at > bounds[1]:
                                bounds[1] = created_at
                        if doc.get("stop") is not True:
                            escuadria_events.append((created_at, esc_key))

                if doc.get("stop") is not True:
                    piece_spec = _resolve_piece_spec(doc)
                    if piece_spec is not None:
                        accepted_piece_specs.append(piece_spec)

        potential_table = sensors_ind.load_escuadria_potential_table()
        fo_restricciones_cfg = report_srv.load_fo_restricciones_config()
        effective_minutes = float(shift_info["effective_minutes"])
        planned_effective_minutes = float(shift_info["planned_effective_minutes"])
        target_lpm_base = sensors_ind.round_lpm(potential_table.get("base_lpm") or 140)
        
        weighted_sum = 0.0
        weighted_count = 0
        table_count = 0
        escuadria_mix = []

        for esc_key, cnt in sorted(escuadria_counts.items(), key=lambda x: x[1], reverse=True):
            pot_lpm, source = sensors_ind.calc_potential_lpm_for_escuadria(esc_key, potential_table, target_lpm_base)
            weighted_sum += pot_lpm * cnt
            weighted_count += cnt
            if source == "tabla":
                table_count += cnt
            escuadria_mix.append({
                "escuadria": esc_key,
                "pieces": int(cnt),
                "potential_lpm": sensors_ind.round_lpm(pot_lpm),
                "source": source,
            })

        target_lpm_dynamic = sensors_ind.round_lpm((weighted_sum / weighted_count) if weighted_count > 0 else target_lpm_base)
        target_lpm = max(1.0, target_lpm_dynamic)
        potential_source = "meta_dinamica_escuadria" if weighted_count > 0 else "meta_base_turno"
        escuadria_coverage_percent = (table_count / weighted_count * 100.0) if weighted_count > 0 else 0.0

        consumo_program_active = speed_srv.get_active_consumo_program(now, potential_table)
        consumo_target_lpm = None
        if consumo_program_active:
            consumo_target_lpm = sensors_ind.round_lpm(consumo_program_active.get("potencial_mix_lpm"))
            target_lpm = max(1.0, consumo_target_lpm)
            potential_source = "programa_consumo_70_30"

        day_local = datetime(now.year, now.month, now.day)
        program_kpi_payload = kpi_srv.compute_consumo_program_kpis_for_day(day_local, potential_table, now_local=now)
        program_rows = list(program_kpi_payload.get("rows") or [])
        now_hhmm = now.strftime("%H:%M")
        program_active_kpi = next(
            (r for r in program_rows if kpi_srv.is_hhmm_in_range(now_hhmm, r.get("inicio"), r.get("termino"))),
            None,
        )

        if consumo_program_active is None and program_rows:
            if program_active_kpi:
                consumo_target_lpm = sensors_ind.round_lpm(program_active_kpi.get("target_ppm"))
                target_lpm = max(1.0, consumo_target_lpm)
                potential_source = "programa_consumo_70_30"

        # Model calculations (KPI Model target)
        kpi_model = kpi_srv.load_kpi_model()
        model_calc = kpi_srv.calc_machine_mix_target(kpi_model, target_lpm, potential_table)

        accepted_total = max(0, count_total - count_rejects)
        reject_percent = (count_rejects / count_total * 100.0) if count_total > 0 else 0.0
        ppm_actual = (count_total / effective_minutes) if effective_minutes > 0 else 0.0
        
        dead_time_stats = get_dead_time_stats(utc_start, utc_end)
        empty_line_stats = get_empty_line_stats(
            piece_timestamps,
            target_lpm,
            utc_start=utc_start,
            utc_end=utc_end,
            colacion_start=shift_info.get("colacion_start"),
            colacion_end=shift_info.get("colacion_end")
        )
        
        productive_minutes = max(0.0, effective_minutes - dead_time_stats["total_minutes"])
        non_operational_minutes = dead_time_stats["total_minutes"] + empty_line_stats["wood_shortage_minutes"]
        available_minutes = max(0.0, effective_minutes - non_operational_minutes)
        target_pieces_current = target_lpm * effective_minutes
        target_pieces_shift = target_lpm * planned_effective_minutes
        
        usage_percent = (available_minutes / effective_minutes * 100.0) if effective_minutes > 0 else 0.0
        ritmo_real_ppm = (accepted_total / available_minutes) if available_minutes > 0 else 0.0
        ritmo_percent = (ritmo_real_ppm / target_lpm * 100.0) if target_lpm > 0 else 0.0
        alimentacion_maquinas_efectividad_percent = ritmo_percent

        fo_method = "tisa_multirestriccion_sin_sap"
        fo_breakdown = report_srv.calc_tisa_multirestriction_fo(
            accepted_piece_specs,
            potential_table,
            turno_name=shift_info.get("name"),
            params=fo_restricciones_cfg,
        )
        fo_potential_minutes_total = sensors_ind.safe_float(fo_breakdown.get("potential_minutes_total"))
        fo_restriction_lpm_avg = sensors_ind.safe_float(fo_breakdown.get("restriction_lpm_avg"))

        if fo_potential_minutes_total > 0 and effective_minutes > 0:
            machine_minutes = max(0.0, effective_minutes)
            machine_minus_dead = max(0.0, machine_minutes - sensors_ind.safe_float(dead_time_stats.get("total_minutes")))

            fo_percent = (fo_potential_minutes_total / machine_minutes * 100.0) if machine_minutes > 0 else 0.0
            usage_percent = (machine_minus_dead / machine_minutes * 100.0) if machine_minutes > 0 else 0.0
            ritmo_percent = (fo_potential_minutes_total / machine_minus_dead * 100.0) if machine_minus_dead > 0 else 0.0
            ritmo_real_ppm = (accepted_total / machine_minus_dead) if machine_minus_dead > 0 else 0.0
            alimentacion_maquinas_efectividad_percent = ritmo_percent

            fo_effective_total = int(sensors_ind.safe_float(fo_breakdown.get("pieces_evaluated")))
            fo_expected_total = machine_minutes * max(0.0, fo_restriction_lpm_avg)
            fo_waiting_program = False

            bottleneck_counts = fo_breakdown.get("bottleneck_counts") or {}
            component_means = fo_breakdown.get("component_means") or {}
            total_eval = max(1, int(sensors_ind.safe_float(fo_breakdown.get("pieces_evaluated"))))
            
            line_fill_lost_tmp = max(0.0, sensors_ind.safe_float(empty_line_stats.get("wood_shortage_minutes"))) * max(0.0, target_lpm)
            line_fill_total_tmp = count_total + line_fill_lost_tmp
            line_fill_percent_tmp = (count_total / line_fill_total_tmp * 100.0) if line_fill_total_tmp > 0 else 0.0

            fo_escuadria_rows = [
                {
                    "tipo": "Restriccion",
                    "escuadria": "Global",
                    "inicio": shift_info["start"].strftime("%H:%M"),
                    "fin": calc_end.strftime("%H:%M"),
                    "minutes": round(machine_minutes, 2),
                    "potential_lpm": round(fo_restriction_lpm_avg, 3),
                    "detencion_minutes": round(sensors_ind.safe_float(dead_time_stats.get("total_minutes")), 2),
                    "wood_shortage_minutes": round(sensors_ind.safe_float(empty_line_stats.get("wood_shortage_minutes")), 2),
                    "pieces_effective": int(sensors_ind.safe_float(fo_breakdown.get("pieces_evaluated"))),
                    "pieces_expected": round(fo_expected_total, 2),
                    "llenado_percent": round(line_fill_percent_tmp, 2),
                    "uso_percent": round(usage_percent, 2),
                    "ritmo_percent": round(ritmo_percent, 2),
                    "factor_percent": round(fo_percent, 3),
                    "source": fo_method,
                    "bottleneck_mix": {
                        k: round((sensors_ind.safe_float(v) / total_eval) * 100.0, 2)
                        for k, v in bottleneck_counts.items()
                    },
                    "component_means_lpm": {
                        k: round(sensors_ind.safe_float(v), 3)
                        for k, v in component_means.items()
                    },
                }
            ]
        else:
            fo_escuadria_rows = []
            fo_percent = 0.0
            fo_effective_total = 0.0
            fo_expected_total = 0.0
            fo_waiting_program = True

        yield_percent = (accepted_total / count_total * 100.0) if count_total > 0 else 0.0
        trim_loss_volume = max(0.0, vol_entrada - vol_salida)
        trim_loss_percent = (trim_loss_volume / vol_entrada * 100.0) if vol_entrada > 0 else 0.0
        rendimiento_real_percent = (vol_salida / vol_entrada * 100.0) if vol_entrada > 0 else 0.0
        rendimiento_esperado_percent = model_calc.get("expected_yield_percent") if model_calc.get("valid") else None
        
        indice_rendimiento_percent = (
            (rendimiento_real_percent / rendimiento_esperado_percent * 100.0)
            if rendimiento_esperado_percent and rendimiento_esperado_percent > 0
            else None
        )
        availability_percent = usage_percent

        # Window Speed
        speed_window_seconds = 60
        window_start = utc_end - timedelta(seconds=speed_window_seconds)
        recent_count = sum(1 for ts in piece_samples if ts >= window_start)
        
        shift_utc_start = shift_info["start"] + timedelta(hours=UTC_OFFSET_HOURS)
        shift_utc_end = shift_info["end"] + timedelta(hours=UTC_OFFSET_HOURS)

        def merge_periods(periods: list) -> list:
            clean = []
            for start_dt, end_dt in periods:
                if not isinstance(start_dt, datetime) or not isinstance(end_dt, datetime) or end_dt <= start_dt:
                    continue
                clean.append((start_dt, end_dt))
            clean.sort(key=lambda item: item[0])
            merged = []
            for start_dt, end_dt in clean:
                if not merged or start_dt > merged[-1][1]:
                    merged.append([start_dt, end_dt])
                else:
                    merged[-1][1] = max(merged[-1][1], end_dt)
            return [(start_dt, end_dt) for start_dt, end_dt in merged]

        def is_in_periods(ts: datetime, periods: list) -> bool:
            for start_dt, end_dt in periods:
                if start_dt <= ts <= end_dt:
                    return True
            return False

        def build_excluded_periods(window_start_dt: datetime) -> list:
            periods = []
            if shift_utc_start > window_start_dt:
                periods.append((window_start_dt, min(utc_end, shift_utc_start)))
            if shift_utc_end < utc_end:
                periods.append((max(window_start_dt, shift_utc_end), utc_end))

            colacion_utc_start = shift_info.get("colacion_start") + timedelta(hours=UTC_OFFSET_HOURS)
            colacion_utc_end = shift_info.get("colacion_end") + timedelta(hours=UTC_OFFSET_HOURS)
            if colacion_utc_end > window_start_dt and colacion_utc_start < utc_end:
                periods.append((max(window_start_dt, colacion_utc_start), min(utc_end, colacion_utc_end)))

            try:
                dead_cursor = mongo.db.dead_times.find(
                    {
                        "timestamp": {
                            "$gte": window_start_dt - timedelta(minutes=15),
                            "$lte": utc_end,
                        }
                    },
                    {"_id": 0, "timestamp": 1, "duration": 1},
                ) if mongo.db is not None else []
                for event in dead_cursor:
                    event_start = event.get("timestamp")
                    duration_sec = max(0.0, sensors_ind.safe_float(event.get("duration")))
                    if not isinstance(event_start, datetime) or duration_sec <= 0:
                        continue
                    event_end = event_start + timedelta(seconds=duration_sec)
                    if event_end <= window_start_dt or event_start >= utc_end:
                        continue
                    periods.append((max(window_start_dt, event_start), min(utc_end, event_end)))
            except Exception:
                pass

            return merge_periods(periods)

        merged_excluded_periods = build_excluded_periods(window_start)
        excluded_seconds = sum((end_dt - start_dt).total_seconds() for start_dt, end_dt in merged_excluded_periods)
        effective_window_seconds = max(0.0, speed_window_seconds - excluded_seconds)
        effective_window_minutes = effective_window_seconds / 60.0

        line_speed_lpm = (recent_count / effective_window_minutes) if effective_window_minutes > 0 else 0.0

        avg_speed_window_seconds = 600
        avg_window_start = utc_end - timedelta(seconds=avg_speed_window_seconds)
        avg_excluded_periods = build_excluded_periods(avg_window_start)
        avg_excluded_seconds = sum((end_dt - start_dt).total_seconds() for start_dt, end_dt in avg_excluded_periods)
        avg_effective_window_seconds = max(0.0, avg_speed_window_seconds - avg_excluded_seconds)

        avg_piece_samples = sorted(ts for ts in piece_samples if avg_window_start <= ts <= utc_end)
        interval_seconds = []
        for prev_ts, next_ts in zip(avg_piece_samples, avg_piece_samples[1:]):
            if is_in_periods(prev_ts, avg_excluded_periods) or is_in_periods(next_ts, avg_excluded_periods):
                continue
            gap = max(0.0, (next_ts - prev_ts).total_seconds())
            if gap <= 0:
                continue
            interval_seconds.append(gap)

        def trimmed_values(values: list, trim_ratio: float = 0.15) -> list:
            ordered = sorted(v for v in values if isinstance(v, (int, float)) and v > 0)
            if not ordered:
                return []
            trim_n = int(len(ordered) * trim_ratio)
            if len(ordered) - (2 * trim_n) >= 3:
                return ordered[trim_n:len(ordered) - trim_n]
            return ordered

        core_intervals = trimmed_values(interval_seconds, 0.15)
        line_avg_cycle_seconds = None
        line_avg_speed_lpm = 0.0
        if core_intervals:
            mid = len(core_intervals) // 2
            if len(core_intervals) % 2 == 0:
                median_interval = (core_intervals[mid - 1] + core_intervals[mid]) / 2.0
            else:
                median_interval = core_intervals[mid]
            mean_interval = sum(core_intervals) / len(core_intervals)
            robust_cycle_seconds = (median_interval * 0.6) + (mean_interval * 0.4)
            line_avg_cycle_seconds = max(0.15, min(10.0, robust_cycle_seconds))
            line_avg_speed_lpm = (60.0 / line_avg_cycle_seconds) if line_avg_cycle_seconds > 0 else 0.0

        avg_length_mm = 0.0
        for ts, length_mm in piece_length_samples:
            if ts < avg_window_start or ts > utc_end:
                continue
            if is_in_periods(ts, avg_excluded_periods):
                continue
            avg_length_mm += max(0.0, sensors_ind.safe_float(length_mm))
            
        line_material_speed_mpm = (
            (avg_length_mm / 1000.0) / (avg_effective_window_seconds / 60.0)
            if avg_effective_window_seconds > 0
            else 0.0
        )

        target_cycle_seconds = (60.0 / target_lpm) if target_lpm > 0 else None
        actual_cycle_seconds = (effective_window_seconds / recent_count) if recent_count > 0 and effective_window_seconds > 0 else None
        line_fill_lost_pieces = max(0.0, empty_line_stats["wood_shortage_minutes"]) * max(0.0, target_lpm)
        line_fill_total_opportunity = count_total + line_fill_lost_pieces
        line_fill_percent = (
            (count_total / line_fill_total_opportunity) * 100.0
            if line_fill_total_opportunity > 0
            else 0.0
        )

        # Stacker 1 kpis
        stacker1_layers_effective = 0.0
        stacker1_layers_target = 0.0
        stacker1_stacking_effectiveness_percent = 0.0
        stacker1_packages_closed = 0
        stacker1_packages_complete = 0
        stacker1_packages_partial = 0
        try:
            stacker1_pipeline = [
                {
                    "$match": {
                        "created_at": {"$gte": utc_start, "$lte": utc_end},
                        "reject": {"$ne": True},
                        "bin_id": {"$gte": 1, "$lte": 30},
                        "package_id": {"$gt": 0},
                    }
                },
                {
                    "$group": {
                        "_id": "$package_id",
                        "pieces": {"$sum": 1},
                        "cfg_layers": {"$last": "$package_size.layers"},
                        "cfg_qty": {"$last": "$package_size.product_quantity"},
                        "last_dt": {"$max": "$created_at"},
                    }
                },
                {"$sort": {"last_dt": -1}},
                {"$limit": 1200},
            ]

            stacker1_rows = list(mongo.db.datalogger_products.aggregate(stacker1_pipeline, allowDiskUse=True))
            active_pkg_ids = {
                d.get("package_id")
                for d in mongo.db.bin_statuses.find(
                    {"bin_id": {"$gte": 1, "$lte": 30}},
                    {"package_id": 1},
                )
                if d.get("package_id")
            }

            closed_rows = [r for r in stacker1_rows if r.get("_id") not in active_pkg_ids]
            stacker1_packages_closed = len(closed_rows)

            for r in closed_rows:
                cfg_layers = sensors_ind.safe_float(r.get("cfg_layers"))
                cfg_qty = sensors_ind.safe_float(r.get("cfg_qty"))
                pieces_val = sensors_ind.safe_float(r.get("pieces"))
                if cfg_layers <= 0 or cfg_qty <= 0:
                    continue

                layers_eff = pieces_val * cfg_layers / cfg_qty
                stacker1_layers_effective += layers_eff
                stacker1_layers_target += cfg_layers

                if pieces_val >= (0.95 * cfg_qty):
                    stacker1_packages_complete += 1
                else:
                    stacker1_packages_partial += 1

            if stacker1_layers_target > 0:
                stacker1_stacking_effectiveness_percent = (
                    stacker1_layers_effective / stacker1_layers_target * 100.0
                )
        except Exception:
            pass

        response_payload = {
            "total": count_total,
            "accepted_total": accepted_total,
            "source_offset_hours": UTC_OFFSET_HOURS,
            "rejects": count_rejects,
            "reject_percent": reject_percent,
            "staker2_total": count_staker2,
            "unclass_to_33": count_unclass_33,
            "vol_entrada": vol_entrada,
            "vol_salida": vol_salida,
            "trim_loss_volume": trim_loss_volume,
            "trim_loss_percent": trim_loss_percent,
            "long_entrada": long_entrada,
            "long_salida": long_salida,
            "ppm_actual": ppm_actual,
            "yield_percent": yield_percent,
            "fo_percent": round(fo_percent, 3),
            "fo_method": fo_method,
            "fo_waiting_program": fo_waiting_program,
            "fo_escuadria_rows": fo_escuadria_rows,
            "fo_effective_total": int(fo_effective_total),
            "fo_expected_total": round(fo_expected_total, 2),
            "fo_potential_minutes_total": round(fo_potential_minutes_total, 3),
            "fo_restriction_lpm_avg": round(fo_restriction_lpm_avg, 3),
            "fo_restriction_bottleneck_counts": fo_breakdown.get("bottleneck_counts") or {},
            "fo_restriction_component_means_lpm": {
                k: round(sensors_ind.safe_float(v), 3)
                for k, v in (fo_breakdown.get("component_means") or {}).items()
            },
            "fo_restricciones_config_file": FO_RESTRICCIONES_CONFIG_FILE,
            "usage_percent": round(usage_percent, 3),
            "ritmo_percent": round(ritmo_percent, 3),
            "ritmo_real_ppm": round(ritmo_real_ppm, 3),
            "alimentacion_maquinas_efectividad_percent": round(alimentacion_maquinas_efectividad_percent, 3),
            "target_pieces_current": round(target_pieces_current, 2),
            "target_pieces_shift": round(target_pieces_shift, 2),
            "productive_minutes": round(productive_minutes, 3),
            "available_minutes": round(available_minutes, 3),
            "dead_time_minutes_total": dead_time_stats["total_minutes"],
            "dead_time_minutes_fault": dead_time_stats["fault_minutes"],
            "dead_time_minutes_manual": dead_time_stats["manual_minutes"],
            "dead_time_events_total": dead_time_stats["events_total"],
            "wood_shortage_minutes": empty_line_stats["wood_shortage_minutes"],
            "wood_shortage_events": empty_line_stats["wood_shortage_events"],
            "micro_gap_minutes": empty_line_stats["micro_gap_minutes"],
            "micro_gap_events": empty_line_stats["micro_gap_events"],
            "gap_events_ge_3s": empty_line_stats["gap_events_ge_3s"],
            "gap_events_ge_5s": empty_line_stats["gap_events_ge_5s"],
            "gap_events_ge_10s": empty_line_stats["gap_events_ge_10s"],
            "nominal_gap_seconds": empty_line_stats["nominal_gap_seconds"],
            "real_gap_threshold_seconds": empty_line_stats["real_gap_threshold_seconds"],
            "top_empty_gaps": empty_line_stats["top_empty_gaps"],
            "last_effective_piece_at": empty_line_stats["last_effective_piece_at"],
            "availability_percent": availability_percent,
            "speed_window_seconds": speed_window_seconds,
            "line_effective_window_seconds": round(effective_window_seconds, 3),
            "line_speed_lpm": line_speed_lpm,
            "line_avg_speed_window_seconds": avg_speed_window_seconds,
            "line_avg_effective_window_seconds": round(avg_effective_window_seconds, 3),
            "line_avg_speed_lpm": line_avg_speed_lpm,
            "line_avg_cycle_seconds": round(line_avg_cycle_seconds, 3) if line_avg_cycle_seconds is not None else None,
            "line_avg_interval_samples": len(core_intervals),
            "line_material_speed_mpm": round(line_material_speed_mpm, 3),
            "line_target_lpm": sensors_ind.round_lpm(target_lpm),
            "line_recent_pieces": recent_count,
            "line_target_cycle_seconds": round(target_cycle_seconds, 3) if target_cycle_seconds is not None else None,
            "line_actual_cycle_seconds": round(actual_cycle_seconds, 3) if actual_cycle_seconds is not None else None,
            "line_fill_percent": round(line_fill_percent, 3),
            "line_fill_produced_pieces": int(count_total),
            "line_fill_lost_pieces": round(line_fill_lost_pieces, 2),
            "line_fill_total_opportunity": round(line_fill_total_opportunity, 2),
            "stacker1_layers_effective": round(stacker1_layers_effective, 2),
            "stacker1_layers_target": round(stacker1_layers_target, 2),
            "stacker1_stacking_effectiveness_percent": round(stacker1_stacking_effectiveness_percent, 2),
            "stacker1_packages_closed": int(stacker1_packages_closed),
            "stacker1_packages_complete": int(stacker1_packages_complete),
            "stacker1_packages_partial": int(stacker1_packages_partial),
            "line_fill_green_percent": sensors_ind.safe_float(shift_info.get("line_fill_green_percent", 95)),
            "line_fill_amber_percent": sensors_ind.safe_float(shift_info.get("line_fill_amber_percent", 80)),
            "timestamp": now.isoformat(),
            "shift_name": shift_info["name"],
            "shift_start": shift_info["start"].isoformat(),
            "shift_end": shift_info["end"].isoformat(),
            "colacion_start": shift_info["colacion_start"].isoformat(),
            "colacion_end": shift_info["colacion_end"].isoformat(),
            "scheduled_minutes": shift_info["scheduled_minutes"],
            "planned_effective_minutes": shift_info["planned_effective_minutes"],
            "effective_minutes": shift_info["effective_minutes"],
            "target_lpm": sensors_ind.round_lpm(target_lpm),
            "target_lpm_base": sensors_ind.round_lpm(target_lpm_base),
            "target_lpm_dynamic": sensors_ind.round_lpm(target_lpm_dynamic),
            "target_lpm_program": sensors_ind.round_lpm(consumo_target_lpm) if consumo_target_lpm is not None else None,
            "target_lpm_model": sensors_ind.round_lpm(model_calc.get("target_lpm")) if model_calc.get("valid") else None,
            "mix_lpm_model": sensors_ind.round_lpm(model_calc.get("mix_lpm")) if model_calc.get("valid") else None,
            "lug_loader_lpm_model": round(sensors_ind.safe_float(model_calc.get("lug_loader_lpm")), 3) if model_calc.get("valid") else None,
            "machine_mix_rows": model_calc.get("rows") if model_calc.get("valid") else [],
            "rendimiento_esperado_percent": round(rendimiento_esperado_percent, 3) if rendimiento_esperado_percent is not None else None,
            "rendimiento_real_percent": round(rendimiento_real_percent, 3),
            "indice_rendimiento_percent": round(indice_rendimiento_percent, 3) if indice_rendimiento_percent is not None else None,
            "potential_source": potential_source,
            "lugloader_source_found": bool(potential_table.get("source_found")),
            "lugloader_source_file": potential_table.get("source_file"),
            "lugloader_warning": potential_table.get("warning"),
            "consumo_program_active": consumo_program_active is not None,
            "consumo_program_item": consumo_program_active,
            "program_kpi_global": program_kpi_payload.get("global"),
            "program_kpi_active": program_active_kpi,
            "escuadria_mix_total_pieces": int(weighted_count),
            "escuadria_coverage_percent": round(escuadria_coverage_percent, 2),
            "escuadria_mix_top": escuadria_mix[:15],
        }
        
        today_stats_cache["ts"] = time.time()
        today_stats_cache["shift_key"] = shift_key
        today_stats_cache["payload"] = response_payload
        return response_payload
    except Exception as e:
        from core.logging import db_logger
        db_logger.error(f"Error in get_today_stats: {e}", exc_info=True)
        cached = today_stats_cache.get("payload")
        if cached is not None:
            return cached
        mongo.switch_to_offline_sim_mode(f"today stats failed: {e}")
        import services.simulation_service as sim_srv
        return sim_srv.get_offline_sim_snapshot().get("stats")

def _resolve_piece_spec(doc: dict):
    p = doc.get("product") or {}
    s = doc.get("sensors") or {}

    t_nom = sensors_ind.safe_float(p.get("thickness_nominal") or p.get("thickness") or s.get("thickness_sensor", {}).get("value"))
    w_nom = sensors_ind.safe_float(p.get("width_nominal") or p.get("width"))
    w_sensor = sensors_ind.safe_float(s.get("width_sensor", {}).get("value"))

    l_in = sensors_ind.safe_float(doc.get("measured_length") or s.get("length_sensor", {}).get("value"))
    len_obj = doc.get("length") or {}
    l_out = sensors_ind.safe_float(len_obj.get("nominal") or len_obj.get("value") or l_in)

    prod_name = str(p.get("name") or p.get("product_name") or p.get("description") or "")
    prod_name_up = prod_name.upper()
    if "RGH" in prod_name_up or "ROUGH" in prod_name_up:
        process_type = "rgh"
    elif "CEP" in prod_name_up or "CEPI" in prod_name_up or "S2S" in prod_name_up or "PLAN" in prod_name_up:
        process_type = "cepillado"
    else:
        process_type = "default"

    if process_type == "cepillado":
        w_base = w_sensor if w_sensor > 0 else w_nom
    elif process_type == "rgh":
        w_base = w_nom if w_nom > 0 else w_sensor
    else:
        w_base = w_nom if w_nom > 0 else w_sensor

    if t_nom <= 0 or w_base <= 0:
        return None

    esc_key = sensors_ind.extract_escuadria_from_name(prod_name)
    if not esc_key:
        esc_key = sensors_ind.normalize_escuadria_key(t_nom, w_base)

    return {
        "thickness_mm": t_nom,
        "width_mm": w_base,
        "length_mm": max(0.0, l_out),
        "escuadria_key": esc_key,
        "process_type": process_type,
    }

# --- MES/MOM Endpoints ---
import services.turno_programa_service as tp_srv
from schemas.turno_schema import TurnoCreateSchema, TurnoUpdateSchema, TurnoCloseSchema
import repositories.shift_instance_repository as shift_repo
import repositories.production_program_repository as program_repo
import services.shift_instance_service as shift_inst_srv
import services.production_program_service as prod_prog_srv
from schemas.mes_schemas import ShiftStartSchema, ShiftUpdateSchema, ShiftCloseSchema, ProgramSaveSchema

@router.get("/api/turnos/current")
def get_current_shift():
    # Obtener el turno actual en PostgreSQL (activo o el borrador más reciente)
    try:
        current = tp_srv.obtener_turno_activo()
        if not current:
            import repositories.postgres_turno_repository as pg_turno_repo
            turnos_list = pg_turno_repo.list_turnos(limit=1)
            if turnos_list and turnos_list[0].get("estado") == "BORRADOR":
                current = turnos_list[0]
        
        return {
            "status": "ok",
            "source": "postgres",
            "shift": current
        }
    except Exception as e:
        from core.logging import logger
        logger.error(f"Error al obtener el turno actual en PostgreSQL: {e}", exc_info=True)
        return {
            "status": "ok",
            "source": "postgres",
            "shift": None
        }

@router.get("/api/turnos/active")
def get_active_shift_pg():
    # Obtiene el turno activo en PostgreSQL
    try:
        active = tp_srv.obtener_turno_activo()
        return {
            "status": "ok",
            "source": "postgres",
            "shift": active
        }
    except Exception as e:
        from core.logging import logger
        logger.error(f"Error al obtener el turno activo en PostgreSQL: {e}", exc_info=True)
        return {
            "status": "ok",
            "source": "postgres",
            "shift": None
        }

@router.post("/api/turnos")
def create_turno_pg(payload: TurnoCreateSchema):
    # Registra un nuevo turno en PostgreSQL aplicando reglas de negocio
    try:
        id_turno = tp_srv.crear_turno(payload.model_dump())
        return {
            "status": "ok",
            "id_turno": id_turno,
            "message": "Turno creado exitosamente en PostgreSQL"
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        from core.logging import logger
        logger.error(f"Error al crear el turno en PostgreSQL: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")

@router.put("/api/turnos/{id_turno}")
def update_turno_pg(id_turno: str, payload: TurnoUpdateSchema):
    # Actualiza la información de un turno en PostgreSQL
    try:
        tp_srv.actualizar_turno(id_turno, payload.model_dump(exclude_unset=True))
        return {
            "status": "ok",
            "message": "Turno actualizado exitosamente en PostgreSQL"
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        from core.logging import logger
        logger.error(f"Error al actualizar el turno en PostgreSQL: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")

@router.post("/api/turnos/{id_turno}/close")
def close_turno_pg(id_turno: str, payload: Optional[TurnoCloseSchema] = None):
    # Cierra el turno especificado en PostgreSQL y maneja reglas de negocio de programas asociados
    try:
        data = payload.model_dump(exclude_unset=True) if payload else {}
        tp_srv.cerrar_turno(id_turno, data)
        return {
            "status": "ok",
            "message": "Turno cerrado exitosamente en PostgreSQL"
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        from core.logging import logger
        logger.error(f"Error al cerrar el turno en PostgreSQL: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error interno: {str(e)}")

@router.post("/api/turnos/start")
def start_mes_shift(payload: ShiftStartSchema):
    try:
        instance = shift_inst_srv.start_shift(
            nombre=payload.nombre,
            inicio=payload.inicio,
            termino=payload.termino,
            colacion=payload.colacion,
            supervisor=payload.supervisor,
            operador=payload.operador,
            line_fill_green_percent=payload.line_fill_green_percent or 95.0,
            line_fill_amber_percent=payload.line_fill_amber_percent or 80.0,
            jornada=payload.jornada,
            observaciones_inicio=payload.observaciones_inicio
        )
        return {"status": "ok", "shift": instance}
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error al iniciar turno: {str(e)}"})

@router.post("/api/turnos/update")
def update_mes_shift(payload: ShiftUpdateSchema):
    try:
        active = shift_inst_srv.get_active_shift()
        if not active:
            return JSONResponse(status_code=400, content={"error": "No hay un turno activo en ejecución para actualizar."})
        
        instance = shift_inst_srv.update_shift_details(
            instance_id=active["id"],
            supervisor=payload.supervisor,
            operador=payload.operador,
            nombre=payload.nombre,
            inicio=payload.inicio,
            termino=payload.termino,
            colacion=payload.colacion,
            jornada=payload.jornada,
            observaciones_inicio=payload.observaciones_inicio,
            observaciones_cierre=payload.observaciones_cierre
        )
        return {"status": "ok", "shift": instance}
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error al actualizar turno: {str(e)}"})

@router.get("/api/turnos/close-preview")
def get_close_shift_preview():
    try:
        active = shift_inst_srv.get_active_shift()
        if not active:
            return JSONResponse(status_code=400, content={"error": "No hay un turno activo en ejecución para previsualizar."})
        
        preview = shift_inst_srv.get_shift_close_preview(active["id"])
        return {"status": "ok", "preview": preview}
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error al obtener vista previa de cierre: {str(e)}"})

@router.post("/api/turnos/close")
def close_mes_shift(payload: Optional[ShiftCloseSchema] = Body(None)):
    try:
        active = shift_inst_srv.get_active_shift()
        if not active:
            return JSONResponse(status_code=400, content={"error": "No hay un turno activo en ejecución para cerrar."})
        
        obs_cierre = payload.observaciones_cierre if payload else None
        closed = shift_inst_srv.close_active_shift(active["id"], observaciones_cierre=obs_cierre)
        return {"status": "ok", "shift": closed}
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error al cerrar turno: {str(e)}"})

@router.get("/api/turnos/history")
def get_mes_shifts_history(limit: int = 50):
    try:
        history = shift_inst_srv.get_shift_history(limit)
        return {"status": "ok", "history": history}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error cargando historial de turnos: {str(e)}"})



@router.post("/api/program/save")
def save_program_mes(payload: ProgramSaveSchema):
    try:
        active = shift_inst_srv.get_current_shift()
        if not active:
            return JSONResponse(status_code=400, content={"error": "No puede existir programa ACTIVE sin turno ACTIVE."})
        saved = prod_prog_srv.save_program_segments(int(active["id"]), [item.model_dump() for item in payload.items])
        return {"status": "ok", **saved}
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando programa: {str(e)}"})

@router.post("/api/program/activate")
def activate_program_mes():
    try:
        active = shift_inst_srv.get_active_shift()
        if not active:
            return JSONResponse(status_code=400, content={"error": "No puede existir programa ACTIVE sin turno ACTIVE."})
        result = prod_prog_srv.activate_program(int(active["id"]))
        return {"status": "ok", **result}
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error activando programa: {str(e)}"})

@router.post("/api/program/clear")
def clear_program_mes():
    try:
        active = shift_inst_srv.get_current_shift()
        if not active:
            return JSONResponse(status_code=400, content={"error": "No hay turno ACTIVE para limpiar programa."})
        result = prod_prog_srv.clear_program_segments(int(active["id"]))
        return {"status": "ok", **result}
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error limpiando programa: {str(e)}"})
