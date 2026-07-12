from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Response, Request, UploadFile, File
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, StreamingResponse
import uvicorn
import pymongo
import stomp
import threading
import json
import os
import sys
import asyncio
import re
import math
import sqlite3
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import List, Any, Dict
from bson import ObjectId
from bson.errors import InvalidId

# Calcula dinámicamente el offset de zona horaria local respecto a UTC (para cambios de horario verano/invierno como en Chile)
def __calc_utc_offset():
    diff = datetime.utcnow() - datetime.now()
    return round(diff.total_seconds() / 3600)
UTC_OFFSET_HOURS = __calc_utc_offset()
LINE_MAX_LPM = 140.0

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, "..", ".."))

IS_FROZEN = bool(getattr(sys, "frozen", False))
RESOURCE_ROOT = getattr(sys, "_MEIPASS", PROJECT_ROOT) if IS_FROZEN else PROJECT_ROOT
RUNTIME_ROOT = os.path.dirname(sys.executable) if IS_FROZEN else PROJECT_ROOT

SHIFT_CONFIG_FILE = os.path.join(RUNTIME_ROOT, "shift_config.json")
STAFF_CONFIG_FILE = os.path.join(RUNTIME_ROOT, "staff_config.json")
SHIFT_PRESETS_FILE = os.path.join(RUNTIME_ROOT, "shift_presets.json")
ESCUADRIA_POTENTIAL_FILE = os.path.join(RUNTIME_ROOT, "escuadria_potential.json")
KPI_MODEL_FILE = os.path.join(RUNTIME_ROOT, "kpi_model.json")
CONSUMO_PROGRAMA_FILE = os.path.join(RUNTIME_ROOT, "consumo_programa.json")
INDICADORES_HISTORY_DB_FILE = os.path.join(RUNTIME_ROOT, "indicadores_turnos.sqlite3")
FO_RESTRICCIONES_CONFIG_FILE = os.path.join(RUNTIME_ROOT, "fo_restricciones_config.json")
ESCUADRIA_SPEEDS_XLSX_RUNTIME = os.path.join(RUNTIME_ROOT, "src", "frontend", "modelo", "Velocidades Sorter.xlsx")
ESCUADRIA_SPEEDS_XLSX_RESOURCE = os.path.join(RESOURCE_ROOT, "src", "frontend", "modelo", "Velocidades Sorter.xlsx")
VELOCIDADES_LUGLOADER_FILE_RUNTIME = os.path.join(RUNTIME_ROOT, "src", "frontend", "modelo", "velocidades_Lugloader.json")
VELOCIDADES_LUGLOADER_FILE_RESOURCE = os.path.join(RESOURCE_ROOT, "src", "frontend", "modelo", "velocidades_Lugloader.json")


app = FastAPI(title="DryMill")

def env_int(name: str, default: int, min_value: int = None, max_value: int = None) -> int:
    try:
        value = int(os.getenv(name, default))
    except (TypeError, ValueError):
        value = default
    if min_value is not None:
        value = max(min_value, value)
    if max_value is not None:
        value = min(max_value, value)
    return value

def parse_iso_or_none(value: str):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None

def init_indicadores_history_db() -> None:
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS indicadores_shift_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shift_signature TEXT NOT NULL,
                shift_date TEXT,
                shift_name TEXT,
                shift_start TEXT,
                shift_end TEXT,
                colacion TEXT,
                supervisor TEXT,
                operador TEXT,
                total_programs INTEGER NOT NULL DEFAULT 0,
                total_rows INTEGER NOT NULL DEFAULT 0,
                total_pieces INTEGER NOT NULL DEFAULT 0,
                archived_at TEXT NOT NULL,
                source TEXT,
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

def init_speed_history_db() -> None:
    """Crea la tabla speed_bucket_history en el mismo SQLite de indicadores si no existe."""
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS speed_bucket_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shift_signature TEXT NOT NULL,
                shift_date TEXT,
                shift_name TEXT,
                bucket_minutes INTEGER NOT NULL,
                bucket_start TEXT NOT NULL,
                bucket_end TEXT NOT NULL,
                program_id TEXT,
                program_name TEXT,
                escuadria_cepilladora TEXT,
                escuadria_sorter TEXT,
                real_lpm REAL NOT NULL DEFAULT 0,
                potential_lpm REAL NOT NULL DEFAULT 0,
                cumplimiento_percent REAL NOT NULL DEFAULT 0,
                pieces_count INTEGER NOT NULL DEFAULT 0,
                expected_pieces REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                payload_json TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_speed_bucket_sig ON speed_bucket_history(shift_signature, bucket_minutes)"
        )
        conn.commit()
    finally:
        conn.close()


def _get_active_consumo_item_at_local_time(local_dt: datetime, program_items: list, potential_table: dict):
    """Retorna el item del programa de consumo activo (con potencial calculado) para un instante local."""
    minutes_now = local_dt.hour * 60 + local_dt.minute
    for item in program_items:
        if not item.get("activo", True):
            continue
        start_min = hhmm_to_minutes(item.get("inicio"))
        end_min = hhmm_to_minutes(item.get("termino"))
        if start_min is None or end_min is None:
            continue
        intervals = _split_interval_minutes(start_min, end_min)
        for i_start, i_end in intervals:
            if i_start <= minutes_now < i_end:
                return _calc_consumo_item_with_potential(item, potential_table)
    return None


def compute_speed_buckets_for_shift(bucket_minutes: int, fecha: str = None) -> dict:
    """
    Calcula velocidad real vs potencial en buckets de tiempo para un turno.
    - bucket_minutes: 1, 10, 30 o 60
    - fecha: 'YYYY-MM-DD' (None = hoy)
    Retorna dict con shift_info + lista de buckets cronológica.
    """
    VALID_BUCKETS = {1, 10, 30, 60}
    if bucket_minutes not in VALID_BUCKETS:
        bucket_minutes = 10

    # --- Resolver fecha ---
    now_local = datetime.now()
    if fecha:
        try:
            day_local = datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            day_local = datetime(now_local.year, now_local.month, now_local.day)
    else:
        day_local = datetime(now_local.year, now_local.month, now_local.day)

    # Para historial (fecha != hoy) el corte es fin del turno.
    is_today = (day_local.date() == now_local.date())

    # --- Info del turno ---
    # get_shift_info espera un datetime para calcular efectivo; para historial usamos fin del día.
    ref_time = now_local if is_today else (day_local + timedelta(hours=23, minutes=59))
    shift_info = get_shift_info(ref_time)

    shift_start: datetime = shift_info["start"]
    shift_end: datetime = shift_info["end"]

    # Corrección de fecha: get_shift_info devuelve fechas relativas a ref_time.
    # Para fecha histórica anclar correctamente al día pedido.
    if not is_today:
        delta_days = (day_local.date() - shift_start.date())
        if delta_days.days != 0:
            shift_start = shift_start + timedelta(days=delta_days.days)
            shift_end = shift_end + timedelta(days=delta_days.days)

    # Límite real: no proyectar más allá de "ahora" para el turno actual.
    if is_today:
        effective_end = min(now_local, shift_end)
    else:
        effective_end = shift_end

    if effective_end <= shift_start:
        return {
            "shift": shift_info,
            "items": [],
            "degraded_mode": False,
        }

    # --- Programa de consumo ---
    program = load_consumo_program()
    program_items = [i for i in (program.get("items") or []) if i.get("activo", True)]
    potential_table = load_escuadria_potential_table()

    # --- Generar buckets ---
    buckets = []
    cursor_local = shift_start
    colacion_start: datetime = shift_info["colacion_start"]
    colacion_end: datetime = shift_info["colacion_end"]

    while cursor_local < effective_end:
        bk_start = cursor_local
        bk_end = min(cursor_local + timedelta(minutes=bucket_minutes), effective_end)
        cursor_local = bk_end

        # Omitir buckets que caen enteramente dentro de la colación.
        if bk_end <= colacion_start or bk_start >= colacion_end:
            pass  # bucket fuera de colación, procesar
        else:
            # Bucket parcialmente en colación: ajustar o saltar.
            if bk_start >= colacion_start and bk_end <= colacion_end:
                continue  # Completamente dentro de colación
            # Parcialmente solapado: truncar al inicio de la colación o al fin.
            if bk_start < colacion_start < bk_end:
                bk_end = colacion_start
            elif colacion_start <= bk_start < colacion_end:
                bk_start = colacion_end
                if bk_start >= effective_end:
                    continue

        real_minutes = max(0.0, (bk_end - bk_start).total_seconds() / 60.0)
        if real_minutes <= 0:
            continue

        # --- Contar piezas desde MongoDB ---
        pieces_count = 0
        piece_timestamps = []
        degraded = False
        bk_start_utc = bk_start + timedelta(hours=UTC_OFFSET_HOURS)
        bk_end_utc = bk_end + timedelta(hours=UTC_OFFSET_HOURS)
        if db is not None:
            try:
                cursor_docs = db.datalogger_products.find(
                    {
                        "created_at": {"$gte": bk_start_utc, "$lt": bk_end_utc},
                        "reject": {"$ne": True},
                        "stop": {"$ne": True},
                    },
                    {"_id": 0, "created_at": 1},
                ).sort("created_at", 1)
                for doc in cursor_docs:
                    ts = doc.get("created_at")
                    if isinstance(ts, datetime):
                        piece_timestamps.append(ts)
                pieces_count = len(piece_timestamps)
            except Exception:
                degraded = True
        else:
            degraded = True

        # --- Programa activo en el punto medio del bucket ---
        mid_local = bk_start + timedelta(seconds=(bk_end - bk_start).total_seconds() / 2)
        active_item = _get_active_consumo_item_at_local_time(mid_local, program_items, potential_table)

        program_id = None
        program_name = None
        escuadria_cep = None
        escuadria_sort = None
        potential_lpm = 0.0

        if active_item:
            program_id = active_item.get("id")
            program_name = active_item.get("nombre")
            escuadria_cep = active_item.get("escuadria_cepilladora")
            escuadria_sort = active_item.get("escuadria_sorter")
            potential_lpm = safe_float(active_item.get("potencial_mix_lpm")) or 0.0

        # Velocidad real ajustada por alimentación: estimación liviana por gap
        # para no cargar la API con consultas extra por bucket.
        feed_missing_pieces = 0.0
        if potential_lpm > 0 and len(piece_timestamps) >= 2:
            nominal_gap_seconds = max(0.1, 60.0 / potential_lpm)
            real_gap_threshold_seconds = 3.0
            shortage_seconds = 0.0
            for prev_ts, next_ts in zip(piece_timestamps, piece_timestamps[1:]):
                gap = max(0.0, (next_ts - prev_ts).total_seconds())
                if gap > real_gap_threshold_seconds:
                    shortage_seconds += max(0.0, gap - nominal_gap_seconds)
            feed_missing_pieces = (shortage_seconds / 60.0) * potential_lpm

        real_lpm_base = pieces_count / real_minutes if real_minutes > 0 else 0.0
        real_lpm = ((pieces_count + feed_missing_pieces) / real_minutes) if real_minutes > 0 else 0.0

        cumplimiento = (real_lpm / potential_lpm * 100.0) if potential_lpm > 0 else 0.0

        expected_pieces = potential_lpm * real_minutes

        buckets.append({
            "bucket_start": bk_start.isoformat(),
            "bucket_end": bk_end.isoformat(),
            "label": bk_start.strftime("%H:%M"),
            "program_id": program_id,
            "program_name": program_name,
            "escuadria_cepilladora": escuadria_cep,
            "escuadria_sorter": escuadria_sort,
            "real_lpm_base": round(real_lpm_base, 2),
            "real_lpm": round(real_lpm, 2),
            "potential_lpm": round(potential_lpm, 2),
            "cumplimiento_percent": round(min(cumplimiento, 200.0), 2),
            "pieces_count": int(pieces_count),
            "feed_missing_pieces": round(feed_missing_pieces, 2),
            "expected_pieces": round(expected_pieces, 1),
            "_degraded": degraded,
        })

    # --- Resumen ---
    total_pieces = sum(b["pieces_count"] for b in buckets)
    total_expected = sum(b["expected_pieces"] for b in buckets)
    real_values = [b["real_lpm"] for b in buckets if b["real_lpm"] > 0]
    pot_values = [b["potential_lpm"] for b in buckets if b["potential_lpm"] > 0]
    real_avg = round(sum(real_values) / len(real_values), 2) if real_values else 0.0
    pot_avg = round(sum(pot_values) / len(pot_values), 2) if pot_values else 0.0
    global_cumpl = round((real_avg / pot_avg * 100.0), 2) if pot_avg > 0 else 0.0
    has_degraded = any(b.get("_degraded") for b in buckets)

    # Limpiar flag interno antes de retornar
    for b in buckets:
        b.pop("_degraded", None)

    return {
        "shift": {
            "name": shift_info.get("name"),
            "start": shift_start.isoformat(),
            "end": shift_end.isoformat(),
            "effective_end": effective_end.isoformat(),
        },
        "summary": {
            "real_lpm_avg": real_avg,
            "potential_lpm_avg": pot_avg,
            "cumplimiento_percent": global_cumpl,
            "pieces_total": total_pieces,
            "expected_total": round(total_expected, 1),
        },
        "items": buckets,
        "degraded_mode": has_degraded or (db is None),
    }


def archive_indicadores_shift_payload(payload: dict) -> dict:
    shift = payload.get("shift") if isinstance(payload.get("shift"), dict) else {}
    rows = payload.get("rows") if isinstance(payload.get("rows"), list) else []
    active_program = payload.get("activeProgram") if isinstance(payload.get("activeProgram"), dict) else None
    draft_program = payload.get("draftProgram") if isinstance(payload.get("draftProgram"), dict) else None
    program_piece_totals = payload.get("programPieceTotals") if isinstance(payload.get("programPieceTotals"), dict) else {}
    program_runtime_metrics = payload.get("programRuntimeMetrics") if isinstance(payload.get("programRuntimeMetrics"), dict) else {}
    program_counter = payload.get("programCounter")
    shift_signature = str(payload.get("shiftSignature") or "").strip()
    if not shift_signature:
        shift_signature = "sin-firma"

    total_pieces = 0
    for row in rows:
        if isinstance(row, dict):
            try:
                total_pieces += int(float(row.get("piezas") or 0))
            except Exception:
                continue

    safe_payload = {
        "shiftSignature": shift_signature,
        "shift": shift,
        "rows": rows,
        "activeProgram": active_program,
        "draftProgram": draft_program,
        "programPieceTotals": program_piece_totals,
        "programRuntimeMetrics": program_runtime_metrics,
        "programCounter": program_counter,
        "archivedAt": datetime.now().isoformat(),
        "source": str(payload.get("source") or "frontend_auto_reset"),
    }

    init_indicadores_history_db()
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO indicadores_shift_history (
                shift_signature, shift_date, shift_name, shift_start, shift_end,
                colacion, supervisor, operador, total_programs, total_rows,
                total_pieces, archived_at, source, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                shift_signature,
                str(shift.get("fecha") or ""),
                str(shift.get("nombre") or ""),
                str(shift.get("inicio") or ""),
                str(shift.get("termino") or ""),
                str(shift.get("colacion") or ""),
                str(shift.get("supervisor") or ""),
                str(shift.get("operador") or ""),
                len({str((row or {}).get("programId") or "") for row in rows if isinstance(row, dict)}),
                len(rows),
                total_pieces,
                safe_payload["archivedAt"],
                safe_payload["source"],
                json.dumps(safe_payload, ensure_ascii=False),
            )
        )
        conn.commit()
        return {
            "status": "ok",
            "history_id": cur.lastrowid,
            "total_rows": len(rows),
            "total_pieces": total_pieces,
        }
    finally:
        conn.close()

def parse_hhmm_or_none(value: str):
    try:
        if not isinstance(value, str):
            return None
        return datetime.strptime(value, "%H:%M")
    except (TypeError, ValueError):
        return None

def safe_float(value) -> float:
    try:
        if value is None:
            return 0.0
        if isinstance(value, dict):
            value = value.get("nominal") or value.get("value")
        return float(value)
    except Exception:
        return 0.0

def round_lpm(value) -> float:
    return max(1.0, float(round(safe_float(value))))

def is_operations_quiet_window(now: datetime = None) -> bool:
    """Ventana operacional sin línea activa: 17:30 hasta 00:00."""
    dt = now or datetime.now()
    minutes = dt.hour * 60 + dt.minute
    return (17 * 60 + 30) <= minutes < (24 * 60)

def normalize_escuadria_key(thickness_mm, width_mm):
    t = int(round(safe_float(thickness_mm)))
    w = int(round(safe_float(width_mm)))
    if t <= 0 or w <= 0:
        return None
    # Convención habitual en planta: espesor x ancho
    return f"{t}x{w}"

def extract_escuadria_from_name(name_value):
    """Intenta extraer escuadria del texto, ejemplo: 'MOLDURA 45x120 ...'."""
    try:
        txt = str(name_value or "")
        if not txt:
            return None
        match = re.search(r"(\d{2,3})\s*[xX]\s*(\d{2,3})", txt)
        if not match:
            return None
        t_mm = safe_float(match.group(1))
        w_mm = safe_float(match.group(2))
        return normalize_escuadria_key(t_mm, w_mm)
    except Exception:
        return None

def parse_escuadria_key_dims(key: str):
    try:
        txt = str(key or "").lower().replace(" ", "")
        if "x" not in txt:
            return None, None
        a, b = txt.split("x", 1)
        return safe_float(a), safe_float(b)
    except Exception:
        return None, None

def _extract_potential_values_from_payload(raw: dict) -> dict:
    extracted = {}

    values_map = raw.get("values")
    if isinstance(values_map, dict):
        for k, v in values_map.items():
            key = str(k or "").strip().lower().replace(" ", "")
            if not key:
                continue
            try:
                extracted[key] = min(round_lpm(v), round_lpm(LINE_MAX_LPM))
            except Exception:
                continue

    list_candidates = []
    for list_key in ["velocidadddes", "velocidades", "values_list"]:
        rows = raw.get(list_key)
        if isinstance(rows, list):
            list_candidates.append(rows)

    for rows in list_candidates:
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = str(row.get("escuadria") or row.get("key") or "").strip().lower().replace(" ", "")
            if not key:
                continue
            speed_raw = row.get("velocidad_potencial")
            if speed_raw is None:
                speed_raw = row.get("potential_lpm")
            if speed_raw is None:
                speed_raw = row.get("value")
            try:
                extracted[key] = min(round_lpm(speed_raw), round_lpm(LINE_MAX_LPM))
            except Exception:
                continue

    return extracted

def load_potenciales_lugloader_values() -> dict:
    candidates = []
    preferred_files = [
        VELOCIDADES_LUGLOADER_FILE_RUNTIME,
        VELOCIDADES_LUGLOADER_FILE_RESOURCE,
    ]
    for path in preferred_files:
        if path and path not in candidates and os.path.exists(path):
            candidates.append(path)
    warning = None
    source_file = None
    if not candidates:
        warning = "No se encontró el archivo velocidades_Lugloader.json. Se aplicará potencial base 140. Agregue el archivo en la carpeta modelo para cálculos más exactos."
        return {"values": {}, "source_file": None, "warning": warning, "source_found": False}

    for file_path in candidates:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                continue
            extracted = _extract_potential_values_from_payload(raw)
            if extracted:
                source_file = file_path
                return {"values": extracted, "source_file": source_file, "warning": None, "source_found": True}
        except Exception:
            continue
    warning = "No se pudo leer velocidades_Lugloader.json. Se aplicará potencial base 140. Corrija el archivo en la carpeta modelo para cálculos más exactos."
    return {"values": {}, "source_file": source_file, "warning": warning, "source_found": False}

def load_escuadria_potential_table() -> dict:
    defaults = {
        "base_escuadria": "45x120",
        "base_lpm": 140,
        "min_lpm": 1,
        "max_lpm": LINE_MAX_LPM,
        "values": {},
        "warning": None,
        "source_file": None,
        "source_found": False,
    }
    loaded = load_potenciales_lugloader_values()
    values = loaded.get("values") or {}
    if not values:
        out = dict(defaults)
        out["warning"] = loaded.get("warning")
        out["source_file"] = loaded.get("source_file")
        out["source_found"] = bool(loaded.get("source_found"))
        return out

    out = dict(defaults)
    out["values"] = values
    out["base_lpm"] = min(round_lpm(out.get("base_lpm") or 140), round_lpm(LINE_MAX_LPM))
    out["max_lpm"] = min(round_lpm(out.get("max_lpm") or LINE_MAX_LPM), round_lpm(LINE_MAX_LPM))
    out["min_lpm"] = min(round_lpm(out.get("min_lpm") or 1), out["max_lpm"])
    out["warning"] = loaded.get("warning")
    out["source_file"] = loaded.get("source_file")
    out["source_found"] = bool(loaded.get("source_found"))
    return out


def nearest_up_potential_for_escuadria(key: str, values: dict, min_lpm: float, max_lpm: float):
    req_t, req_w = parse_escuadria_key_dims(key)
    req_t = safe_float(req_t)
    req_w = safe_float(req_w)
    if req_t <= 0 or req_w <= 0:
        return None, "fallback"

    parsed = []
    for esc_key, pot in (values or {}).items():
        t, w = parse_escuadria_key_dims(esc_key)
        t = safe_float(t)
        w = safe_float(w)
        if t <= 0 or w <= 0:
            continue
        parsed.append((esc_key, t, w, safe_float(pot)))

    if not parsed:
        return None, "fallback"

    upper_rect = [item for item in parsed if item[1] >= req_t and item[2] >= req_w]
    if upper_rect:
        selected = min(
            upper_rect,
            key=lambda item: ((item[1] - req_t) + (item[2] - req_w), abs((item[1] * item[2]) - (req_t * req_w)))
        )
        return max(min_lpm, min(max_lpm, round_lpm(selected[3]))), "tabla_cercana_arriba"

    req_area = req_t * req_w
    upper_area = [item for item in parsed if (item[1] * item[2]) >= req_area]
    if upper_area:
        selected = min(upper_area, key=lambda item: ((item[1] * item[2]) - req_area, abs(item[1] - req_t) + abs(item[2] - req_w)))
        return max(min_lpm, min(max_lpm, round_lpm(selected[3]))), "tabla_area_arriba"

    selected = max(parsed, key=lambda item: item[1] * item[2])
    return max(min_lpm, min(max_lpm, round_lpm(selected[3]))), "tabla_maxima"

def calc_potential_lpm_for_escuadria(escuadria_key: str, table: dict, base_target_lpm: float):
    if not escuadria_key:
        return min(round_lpm(base_target_lpm), round_lpm(LINE_MAX_LPM)), "fallback"

    key = str(escuadria_key).strip().lower().replace(" ", "")
    min_lpm = round_lpm(table.get("min_lpm") or 80)
    max_lpm = min(round_lpm(table.get("max_lpm") or LINE_MAX_LPM), round_lpm(LINE_MAX_LPM))
    min_lpm = min(min_lpm, max_lpm)
    values = table.get("values") or {}
    if key in values:
        value = round_lpm(values.get(key))
        return max(min_lpm, min(max_lpm, value)), "tabla"

    closest, source = nearest_up_potential_for_escuadria(key, values, min_lpm, max_lpm)
    if closest is not None:
        return round_lpm(closest), source

    return min(round_lpm(base_target_lpm), max_lpm), "fallback"

def normalize_key_text(value: str) -> str:
    return str(value or "").strip().lower().replace(" ", "")

def normalize_borde_mm_for_volume(raw_mm) -> float:
    """Regla operativa: considerar solo >100 mm y redondear al pie superior (305 mm)."""
    value = safe_float(raw_mm)
    if value <= 100:
        return 0.0
    return float(math.ceil(value / 305.0) * 305)

def calc_borde_volume_m3(raw_borde_mm, ancho_mm, espesor_mm) -> float:
    borde_mm = normalize_borde_mm_for_volume(raw_borde_mm)
    if borde_mm <= 0:
        return 0.0
    ancho = safe_float(ancho_mm)
    espesor = safe_float(espesor_mm)
    if ancho <= 0 or espesor <= 0:
        return 0.0
    # Convierte mm^3 a m^3
    return round((borde_mm * ancho * espesor) / 1_000_000_000.0, 6)

def default_kpi_model() -> dict:
    return {
        "lug_loader_lpm": 126,
        "machines": [
            {
                "name": "cepilladora",
                "share_percent": 70,
                "default_program": "19x85",
                "input_escuadria": "45x120",
                "output_escuadria": "19x85",
            },
            {
                "name": "linea_rustica",
                "share_percent": 30,
                "default_program": "45x120",
                "input_escuadria": "45x120",
                "output_escuadria": "45x120",
            },
        ],
        "programs_by_machine": {
            "cepilladora": "19x85",
            "linea_rustica": "45x120",
        },
        "product_potential_lpm": {
            "19x85": 140,
            "45x120": 77,
        },
    }

def normalize_kpi_model(raw: dict) -> dict:
    model = default_kpi_model()
    if not isinstance(raw, dict):
        return model

    model["lug_loader_lpm"] = safe_float(raw.get("lug_loader_lpm") or model["lug_loader_lpm"])

    machines = raw.get("machines")
    if isinstance(machines, list):
        clean = []
        for m in machines:
            if not isinstance(m, dict):
                continue
            name = str(m.get("name") or "").strip()
            if not name:
                continue
            clean.append({
                "name": name,
                "share_percent": safe_float(m.get("share_percent")),
                "default_program": str(m.get("default_program") or "").strip(),
                "input_escuadria": str(m.get("input_escuadria") or "").strip(),
                "output_escuadria": str(m.get("output_escuadria") or "").strip(),
            })
        if clean:
            model["machines"] = clean

    prog = raw.get("programs_by_machine")
    if isinstance(prog, dict):
        model["programs_by_machine"] = {
            str(k).strip(): str(v).strip()
            for k, v in prog.items()
            if str(k).strip() and str(v).strip()
        }

    ppl = raw.get("product_potential_lpm")
    if isinstance(ppl, dict):
        clean_ppl = {}
        for k, v in ppl.items():
            key = normalize_key_text(k)
            if not key:
                continue
            fv = safe_float(v)
            if fv > 0:
                clean_ppl[key] = fv
        if clean_ppl:
            model["product_potential_lpm"] = clean_ppl

    # Normalizar llaves del mapeo de programas para lectura consistente.
    model["programs_by_machine"] = {
        normalize_key_text(k): normalize_key_text(v)
        for k, v in (model.get("programs_by_machine") or {}).items()
    }
    model["product_potential_lpm"] = {
        normalize_key_text(k): safe_float(v)
        for k, v in (model.get("product_potential_lpm") or {}).items()
        if safe_float(v) > 0
    }

    return model

def load_kpi_model() -> dict:
    if not os.path.exists(KPI_MODEL_FILE):
        return default_kpi_model()
    try:
        with open(KPI_MODEL_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return normalize_kpi_model(raw)
    except Exception:
        return default_kpi_model()

def save_kpi_model(model: dict) -> None:
    normalized = normalize_kpi_model(model)
    with open(KPI_MODEL_FILE, "w", encoding="utf-8") as f:
        json.dump(normalized, f, ensure_ascii=False, indent=2)

def calc_machine_mix_target(model: dict, fallback_target_lpm: float, escuadria_table: dict) -> dict:
    machines = model.get("machines") or []
    if not machines:
        return {
            "valid": False,
            "target_lpm": max(1.0, safe_float(fallback_target_lpm)),
            "mix_lpm": 0.0,
            "lug_loader_lpm": safe_float(model.get("lug_loader_lpm")),
            "rows": [],
            "expected_yield_percent": None,
        }

    total_share = sum(max(0.0, safe_float(m.get("share_percent"))) for m in machines)
    if total_share <= 0:
        return {
            "valid": False,
            "target_lpm": max(1.0, safe_float(fallback_target_lpm)),
            "mix_lpm": 0.0,
            "lug_loader_lpm": safe_float(model.get("lug_loader_lpm")),
            "rows": [],
            "expected_yield_percent": None,
        }

    progs = model.get("programs_by_machine") or {}
    pot_map = model.get("product_potential_lpm") or {}
    rows = []
    mix_lpm = 0.0
    expected_yield_ratio = 0.0
    has_yield = False

    for m in machines:
        m_name_raw = str(m.get("name") or "").strip()
        m_name = normalize_key_text(m_name_raw)
        share_pct_raw = max(0.0, safe_float(m.get("share_percent")))
        share_ratio = share_pct_raw / total_share

        program_key = normalize_key_text(progs.get(m_name) or m.get("default_program"))
        product_lpm = safe_float(pot_map.get(program_key))
        source = "modelo"
        if product_lpm <= 0:
            product_lpm, source = calc_potential_lpm_for_escuadria(program_key, escuadria_table, fallback_target_lpm)
            source = f"{source}_fallback"

        weighted_lpm = product_lpm * share_ratio
        mix_lpm += weighted_lpm

        in_key = normalize_key_text(m.get("input_escuadria"))
        out_key = normalize_key_text(m.get("output_escuadria") or program_key)
        in_t, in_w = parse_escuadria_key_dims(in_key)
        out_t, out_w = parse_escuadria_key_dims(out_key)
        in_area = in_t * in_w
        out_area = out_t * out_w
        yield_ratio = (out_area / in_area) if in_area > 0 and out_area > 0 else None
        if yield_ratio is not None:
            has_yield = True
            expected_yield_ratio += yield_ratio * share_ratio

        rows.append({
            "machine": m_name_raw,
            "share_percent": round(share_ratio * 100.0, 3),
            "program": program_key,
            "product_potential_lpm": round(product_lpm, 3),
            "weighted_lpm": round(weighted_lpm, 3),
            "source": source,
            "input_escuadria": in_key,
            "output_escuadria": out_key,
            "expected_yield_ratio": round(yield_ratio, 6) if yield_ratio is not None else None,
        })

    lug_loader_lpm = safe_float(model.get("lug_loader_lpm"))
    target_lpm = mix_lpm
    if lug_loader_lpm > 0:
        target_lpm = min(target_lpm, lug_loader_lpm)

    return {
        "valid": True,
        "target_lpm": max(1.0, safe_float(target_lpm)),
        "mix_lpm": round(mix_lpm, 3),
        "lug_loader_lpm": round(lug_loader_lpm, 3),
        "rows": rows,
        "expected_yield_percent": round(expected_yield_ratio * 100.0, 3) if has_yield else None,
    }

def load_staff_config() -> dict:
    default_data = {"supervisores": [], "operadores": []}
    if not os.path.exists(STAFF_CONFIG_FILE):
        return default_data
    try:
        with open(STAFF_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return default_data
        supervisors = data.get("supervisores", [])
        operators = data.get("operadores", [])
        if not isinstance(supervisors, list):
            supervisors = []
        if not isinstance(operators, list):
            operators = []
        return {
            "supervisores": sorted({str(v).strip() for v in supervisors if str(v).strip()}),
            "operadores": sorted({str(v).strip() for v in operators if str(v).strip()}),
        }
    except Exception:
        return default_data

def save_staff_config(data: dict) -> None:
    clean_data = {
        "supervisores": sorted({str(v).strip() for v in data.get("supervisores", []) if str(v).strip()}),
        "operadores": sorted({str(v).strip() for v in data.get("operadores", []) if str(v).strip()}),
    }
    with open(STAFF_CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(clean_data, f, ensure_ascii=False, indent=2)

def default_shift_presets() -> dict:
    return {
        "Turno 1": {
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "line_fill_green_percent": 95,
            "line_fill_amber_percent": 80,
        },
        "Turno 2": {
            "inicio": "20:00",
            "termino": "08:00",
            "colacion": "01:00",
            "line_fill_green_percent": 95,
            "line_fill_amber_percent": 80,
        },
        "Turno Especial": {
            "inicio": "08:00",
            "termino": "17:30",
            "colacion": "12:15",
            "line_fill_green_percent": 95,
            "line_fill_amber_percent": 80,
        },
    }

def load_shift_presets() -> dict:
    presets = default_shift_presets()
    if not os.path.exists(SHIFT_PRESETS_FILE):
        return presets
    try:
        with open(SHIFT_PRESETS_FILE, "r") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return presets

        for turno_name, turno_data in data.items():
            if not isinstance(turno_name, str) or not isinstance(turno_data, dict):
                continue
            inicio = str(turno_data.get("inicio", "")).strip()
            termino = str(turno_data.get("termino", "")).strip()
            colacion = str(turno_data.get("colacion", "")).strip()
            if parse_hhmm_or_none(inicio) is None:
                continue
            if parse_hhmm_or_none(termino) is None:
                continue
            if parse_hhmm_or_none(colacion) is None:
                continue
            green = turno_data.get("line_fill_green_percent", presets.get(turno_name, {}).get("line_fill_green_percent", 95))
            amber = turno_data.get("line_fill_amber_percent", presets.get(turno_name, {}).get("line_fill_amber_percent", 80))
            try:
                green = float(green)
                amber = float(amber)
            except (TypeError, ValueError):
                green, amber = 95.0, 80.0
            if green <= 0 or green > 200:
                green = 95.0
            if amber < 0 or amber >= green:
                amber = 80.0
            presets[turno_name] = {
                "inicio": inicio,
                "termino": termino,
                "colacion": colacion,
                "line_fill_green_percent": green,
                "line_fill_amber_percent": amber,
            }
        return presets
    except Exception:
        return presets

def save_shift_presets(presets: dict) -> None:
    clean = {}
    for turno_name, turno_data in presets.items():
        if not isinstance(turno_name, str) or not isinstance(turno_data, dict):
            continue
        clean[turno_name] = {
            "inicio": str(turno_data.get("inicio", "")).strip(),
            "termino": str(turno_data.get("termino", "")).strip(),
            "colacion": str(turno_data.get("colacion", "")).strip(),
            "line_fill_green_percent": float(turno_data.get("line_fill_green_percent", 95)),
            "line_fill_amber_percent": float(turno_data.get("line_fill_amber_percent", 80)),
        }
    with open(SHIFT_PRESETS_FILE, "w") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)

def hhmm_to_minutes(value: str):
    dt = parse_hhmm_or_none(value)
    if dt is None:
        return None
    return (dt.hour * 60) + dt.minute

def _split_interval_minutes(start_min: int, end_min: int):
    if start_min is None or end_min is None:
        return []
    if start_min == end_min:
        return [(0, 1440)]
    if end_min > start_min:
        return [(start_min, end_min)]
    return [(start_min, 1440), (0, end_min)]

def _intervals_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    a_parts = _split_interval_minutes(a_start, a_end)
    b_parts = _split_interval_minutes(b_start, b_end)
    for a1, a2 in a_parts:
        for b1, b2 in b_parts:
            if max(a1, b1) < min(a2, b2):
                return True
    return False

def default_consumo_program() -> dict:
    return {
        "version": 1,
        "machine_shares": {
            "cepilladora": 70,
            "sorter": 30,
        },
        "items": [],
    }

def normalize_consumo_program(raw: dict) -> dict:
    base = default_consumo_program()
    if not isinstance(raw, dict):
        return base

    items = raw.get("items")
    clean_items = []
    if isinstance(items, list):
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            inicio = str(item.get("inicio") or "").strip()
            termino = str(item.get("termino") or "").strip()
            if parse_hhmm_or_none(inicio) is None or parse_hhmm_or_none(termino) is None:
                continue

            esc_cep = normalize_key_text(item.get("escuadria_cepilladora") or item.get("escuadria_cep") or "")
            esc_sort = normalize_key_text(item.get("escuadria_sorter") or "")
            if not esc_cep or not esc_sort:
                continue

            item_id = str(item.get("id") or f"program-{idx + 1}").strip()
            if not item_id:
                item_id = f"program-{idx + 1}"

            clean_items.append({
                "id": item_id,
                "nombre": str(item.get("nombre") or f"Tramo {idx + 1}").strip(),
                "inicio": inicio,
                "termino": termino,
                "escuadria_cepilladora": esc_cep,
                "escuadria_sorter": esc_sort,
                "activo": bool(item.get("activo", True)),
            })

    clean_items.sort(key=lambda row: hhmm_to_minutes(row.get("inicio")) or 0)
    base["items"] = clean_items
    return base

def load_consumo_program() -> dict:
    if not os.path.exists(CONSUMO_PROGRAMA_FILE):
        return default_consumo_program()
    try:
        with open(CONSUMO_PROGRAMA_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return normalize_consumo_program(raw)
    except Exception:
        return default_consumo_program()

def save_consumo_program(data: dict) -> dict:
    normalized = normalize_consumo_program(data)
    with open(CONSUMO_PROGRAMA_FILE, "w", encoding="utf-8") as f:
        json.dump(normalized, f, ensure_ascii=False, indent=2)
    return normalized

def validate_consumo_program_no_overlap(program_data: dict):
    items = [i for i in (program_data.get("items") or []) if i.get("activo", True)]
    for i in range(len(items)):
        a = items[i]
        a_start = hhmm_to_minutes(a.get("inicio"))
        a_end = hhmm_to_minutes(a.get("termino"))
        if a_start is None or a_end is None:
            return f"Horario inválido en tramo {a.get('nombre') or a.get('id')}"
        for j in range(i + 1, len(items)):
            b = items[j]
            b_start = hhmm_to_minutes(b.get("inicio"))
            b_end = hhmm_to_minutes(b.get("termino"))
            if b_start is None or b_end is None:
                return f"Horario inválido en tramo {b.get('nombre') or b.get('id')}"
            if _intervals_overlap(a_start, a_end, b_start, b_end):
                return f"Traslape de tramos entre '{a.get('nombre') or a.get('id')}' y '{b.get('nombre') or b.get('id')}'"
    return None

def _calc_consumo_item_with_potential(item: dict, potential_table: dict) -> dict:
    base_lpm = round_lpm(potential_table.get("base_lpm") or 140)
    pot_cep, src_cep = calc_potential_lpm_for_escuadria(item.get("escuadria_cepilladora"), potential_table, base_lpm)
    pot_sort, src_sort = calc_potential_lpm_for_escuadria(item.get("escuadria_sorter"), potential_table, base_lpm)
    mix_lpm = round_lpm((safe_float(pot_cep) * 0.7) + (safe_float(pot_sort) * 0.3))
    out = dict(item)
    out.update({
        "share_cepilladora_percent": 70,
        "share_sorter_percent": 30,
        "potencial_cepilladora_lpm": round_lpm(pot_cep),
        "potencial_sorter_lpm": round_lpm(pot_sort),
        "potencial_mix_lpm": mix_lpm,
        "source_cepilladora": src_cep,
        "source_sorter": src_sort,
    })
    return out

def get_active_consumo_program(now: datetime = None, potential_table: dict = None):
    dt = now or datetime.now()
    minutes_now = (dt.hour * 60) + dt.minute
    program = load_consumo_program()
    table = potential_table or load_escuadria_potential_table()
    for item in (program.get("items") or []):
        if not item.get("activo", True):
            continue
        start_min = hhmm_to_minutes(item.get("inicio"))
        end_min = hhmm_to_minutes(item.get("termino"))
        if start_min is None or end_min is None:
            continue
        intervals = _split_interval_minutes(start_min, end_min)
        for i_start, i_end in intervals:
            if i_start <= minutes_now < i_end:
                return _calc_consumo_item_with_potential(item, table)
    return None

def extract_length(doc: dict) -> float:
    """Helper to get piece length from various MongoDB formats."""
    try:
        # 0. Check embedded 'length' object (Tisa standard)
        l_obj = doc.get('length')
        if isinstance(l_obj, dict):
            # Prefer 'nominal' for display if needed, but 'value' or 'name' might be better
            # In the dashboard, numeric value is best.
            val = l_obj.get('nominal') or l_obj.get('value')
            if val: return float(str(val))
            # If it's a string name, try to parse it
            name = l_obj.get('name', '')
            if name and name.replace('.','').isdigit(): return float(name)

        # 1. Check root field 'length' (backup)
        l = doc.get('length')
        if isinstance(l, (int, float)): return float(l)
            
        # 2. Check 'measured_length' (common in Tisa Datalogger)
        ml = doc.get('measured_length')
        if ml is not None:
            return float(str(ml))
            
        # 3. Check within sensors
        s = doc.get('sensors', {})
        ls = s.get('length_sensor', {})
        if isinstance(ls, dict):
            return float(str(ls.get('value', 0)))
            
        return 0.0
    except:
        return 0.0

def extract_product_name(doc: dict, catalog: dict) -> str:
    """Helper to get product name like the dashboard visualizer."""
    try:
        p_obj = doc.get('product', {})
        l_obj = doc.get('length', {})
        p_name = p_obj.get('name')
        l_name = l_obj.get('name')
        
        if p_name and l_name:
            return f"{p_name} {l_name}"
        elif p_name:
            return p_name
        else:
            p_id = str(doc.get('product_id'))
            return catalog.get(p_id, {}).get('name', 'Sin clasificación')
    except:
        return 'Sin clasificación'


# --- Globals & Configuration ---
TISA_HOST = os.getenv("TISA_HOST", "192.168.22.10")
MONGO_PORT = env_int("MONGO_PORT", 27017, 1, 65535)
MONGO_TIMEOUT_MS = env_int("MONGO_TIMEOUT_MS", 5000, 500, 60000)  # Aumentado: más tolerante con networks lentas
MONGO_SOCKET_TIMEOUT_MS = env_int("MONGO_SOCKET_TIMEOUT_MS", 10000, 500, 120000)  # Aumentado: más tiempo para queries
STOMP_PORT = env_int("STOMP_PORT", 61613, 1, 65535)
STOMP_TOPIC = "/exchange/model/board.new"
POLL_INTERVAL_SECONDS = float(os.getenv("POLL_INTERVAL_SECONDS", "1.0"))

# Raw piece feed (outside Mongo): exclusive counter via STOMP events.
RAW_COUNTER_ENABLED = str(os.getenv("RAW_COUNTER_ENABLED", "true")).strip().lower() in {"1", "true", "yes", "on"}
RAW_COUNTER_STOMP_USER = os.getenv("RAW_COUNTER_STOMP_USER", "tisa")
RAW_COUNTER_STOMP_PASS = os.getenv("RAW_COUNTER_STOMP_PASS", "tisa")
RAW_COUNTER_RECONNECT_SECONDS = env_int("RAW_COUNTER_RECONNECT_SECONDS", 2, 1, 60)  # Reducido: reintentos más frecuentes (2s)
RAW_COUNTER_TOPICS = [
    t.strip() for t in str(
        os.getenv(
            "RAW_COUNTER_TOPICS",
            "/exchange/model/board.new,/exchange/model/piece.new,/topic/pieces,/topic/dry_mill.pieces",
        )
    ).split(",") if t.strip()
]

# WebSocket Clients
active_clients: List[WebSocket] = []
active_clients_lock = threading.Lock()
loop = None

# Cache corta para evitar picos de carga contra TISA en endpoints de alto costo.
TODAY_STATS_CACHE_TTL_SECONDS = env_int("TODAY_STATS_CACHE_TTL_SECONDS", 15, 3, 120)
SHIFT_HISTORY_CACHE_TTL_SECONDS = env_int("SHIFT_HISTORY_CACHE_TTL_SECONDS", 20, 3, 180)
today_stats_cache_lock = threading.Lock()
today_stats_cache: Dict[str, Any] = {
    "ts": 0.0,
    "shift_key": None,
    "payload": None,
}
shift_history_cache_lock = threading.Lock()
shift_history_cache: Dict[str, Any] = {
    "ts": 0.0,
    "key": None,
    "payload": None,
}

raw_counter_lock = threading.Lock()
raw_counter_state: Dict[str, Any] = {
    "started_at": datetime.now(),
    "connected": False,
    "last_event_at": None,
    "last_error": None,
    "topics": list(RAW_COUNTER_TOPICS),
    "total": 0,
    "minute_buckets": {},  # key: "YYYY-mm-ddTHH:MM", value: count
    "recent_keys": deque(maxlen=5000),
    "recent_events": deque(maxlen=50),
}


def _nested_get(d: Dict, dotpath: str, default=None):
    """Access nested dict keys with dot-separated path, e.g. 'sensors.width_sensor.value'."""
    cur = d
    for p in dotpath.split("."):
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p, default)
        if cur is default:
            return default
    return cur


def _raw_event_dt(payload: Dict[str, Any]) -> datetime:
    # Tries common timestamp fields from scanner/broker payloads.
    for key in ("created_at", "timestamp", "ts", "datetime", "date"):
        val = payload.get(key)
        if isinstance(val, datetime):
            return val
        if isinstance(val, (int, float)):
            try:
                # If epoch appears in ms, normalize to seconds.
                sec = float(val) / 1000.0 if float(val) > 2_000_000_000 else float(val)
                return datetime.fromtimestamp(sec)
            except Exception:
                continue
        if isinstance(val, str):
            dt = parse_iso_or_none(val.replace("Z", "+00:00"))
            if isinstance(dt, datetime):
                return dt
    return datetime.now()


def _raw_piece_key(destination: str, payload: Dict[str, Any], fallback_body: str) -> str:
    # Uses stable ids when present; falls back to compact body prefix.
    candidates = (
        payload.get("_id"),
        payload.get("id"),
        payload.get("piece_id"),
        payload.get("board_id"),
        payload.get("serial"),
        payload.get("package_id"),
    )
    for c in candidates:
        if c not in (None, "", 0):
            return f"{destination}|{c}"
    return f"{destination}|{fallback_body[:120]}"


def _ingest_raw_piece_event(destination: str, body_text: str):
    payload: Dict[str, Any] = {}
    try:
        loaded = json.loads(body_text)
        if isinstance(loaded, dict):
            payload = loaded
    except Exception:
        payload = {}

    event_dt = _raw_event_dt(payload)
    minute_key = event_dt.strftime("%Y-%m-%dT%H:%M")
    event_key = _raw_piece_key(destination, payload, body_text)

    with raw_counter_lock:
        recent_keys = raw_counter_state["recent_keys"]
        if event_key in recent_keys:
            return
        recent_keys.append(event_key)
        raw_counter_state["total"] = int(raw_counter_state.get("total") or 0) + 1
        buckets = raw_counter_state["minute_buckets"]
        buckets[minute_key] = int(buckets.get(minute_key) or 0) + 1
        raw_counter_state["last_event_at"] = datetime.now()
        raw_counter_state["recent_events"].append({
            "at": event_dt.isoformat(),
            "destination": destination,
            # Campos del documento TISA disponibles en evento STOMP:
            "reject": payload.get("reject"),
            "stop": payload.get("stop"),
            "bin_id": payload.get("bin_id"),
            "grade_id": _nested_get(payload, "sensors.grading_sensor.mark_id"),
            "thickness": _nested_get(payload, "sensors.thickness_sensor.value"),
            "width": _nested_get(payload, "sensors.width_sensor.value"),
        })


class RawCounterStompListener(stomp.ConnectionListener):
    def on_error(self, frame):
        with raw_counter_lock:
            raw_counter_state["last_error"] = f"broker-error: {getattr(frame, 'body', '')}"

    def on_message(self, frame):
        destination = ""
        try:
            destination = str((frame.headers or {}).get("destination") or "")
        except Exception:
            destination = ""
        body_text = str(getattr(frame, "body", "") or "")
        _ingest_raw_piece_event(destination, body_text)


def run_raw_piece_counter_bridge():
    if not RAW_COUNTER_ENABLED:
        return

    subscription_topics = list(RAW_COUNTER_TOPICS) or [STOMP_TOPIC]
    while True:
        conn = None
        try:
            conn = stomp.Connection([(TISA_HOST, STOMP_PORT)])
            conn.set_listener("raw-counter", RawCounterStompListener())
            conn.connect(RAW_COUNTER_STOMP_USER, RAW_COUNTER_STOMP_PASS, wait=True)

            for idx, topic in enumerate(subscription_topics, start=1):
                conn.subscribe(destination=topic, id=idx, ack="auto")

            with raw_counter_lock:
                raw_counter_state["connected"] = True
                raw_counter_state["last_error"] = None

            while True:
                time.sleep(1.0)
                if not conn.is_connected():
                    raise RuntimeError("stomp disconnected")
        except Exception as e:
            with raw_counter_lock:
                raw_counter_state["connected"] = False
                raw_counter_state["last_error"] = str(e)
            time.sleep(RAW_COUNTER_RECONNECT_SECONDS)
        finally:
            try:
                if conn is not None and conn.is_connected():
                    conn.disconnect()
            except Exception:
                pass

# Database Connection (Read-Only)
DEMO_MODE = False
try:
    client = pymongo.MongoClient(
        TISA_HOST,
        MONGO_PORT,
        serverSelectionTimeoutMS=MONGO_TIMEOUT_MS,
        connectTimeoutMS=MONGO_TIMEOUT_MS,
        socketTimeoutMS=MONGO_SOCKET_TIMEOUT_MS,
        retryWrites=True,
    )
    client.server_info() # Check connection
    db = client.dry_mill
    print(f"[DB] Connected to Tisa MongoDB at {TISA_HOST}")
except Exception as e:
    print(f"[DB] WARNING: Could not connect to MongoDB. Entering DEMO MODE. Error: {e}")
    DEMO_MODE = True
    db = None

# --- Circuit Breaker para MongoDB ---
_db_error_count: int = 0
_db_error_window_start: float = 0.0
_db_circuit_lock = threading.Lock()
DB_CIRCUIT_THRESHOLD = env_int("DB_CIRCUIT_THRESHOLD", 5, 1, 20)  # Aumentado: más tolerancia con errores transitorios
DB_CIRCUIT_WINDOW_SECONDS = 60.0  # ventana de conteo de errores
DB_RECOVERY_INTERVAL_SECONDS = env_int("DB_RECOVERY_INTERVAL_SECONDS", 15, 5, 300)  # Reducido: reintentos más frecuentes

def switch_to_offline_sim_mode(reason: str):
    global DEMO_MODE, db, _db_error_count, _db_error_window_start
    with _db_circuit_lock:
        if DEMO_MODE and db is None:
            return  # Ya en modo offline
        now_ts = time.time()
        # Reiniciar contador si la ventana de tiempo venció
        if now_ts - _db_error_window_start > DB_CIRCUIT_WINDOW_SECONDS:
            _db_error_count = 0
            _db_error_window_start = now_ts
        _db_error_count += 1
        if _db_error_count < DB_CIRCUIT_THRESHOLD:
            print(f"[DB] Error transitorio {_db_error_count}/{DB_CIRCUIT_THRESHOLD}: {reason}")
            return  # Aún dentro del umbral — no abrir circuito
        print(f"[DB] CIRCUIT OPEN ({_db_error_count} errores en {DB_CIRCUIT_WINDOW_SECONDS}s). Reason: {reason}")
        DEMO_MODE = True
        db = None

def _run_db_recovery_loop():
    """Hilo de recuperación: intenta reconectar a MongoDB cada DB_RECOVERY_INTERVAL_SECONDS."""
    global DEMO_MODE, db, client, _db_error_count, _db_error_window_start
    import time as _time
    while True:
        _time.sleep(DB_RECOVERY_INTERVAL_SECONDS)
        with _db_circuit_lock:
            if not DEMO_MODE or db is not None:
                continue  # Nada que recuperar
        # Intento de reconexión fuera del lock para no bloquear endpoints
        try:
            new_client = pymongo.MongoClient(
                TISA_HOST, MONGO_PORT,
                serverSelectionTimeoutMS=MONGO_TIMEOUT_MS,
                connectTimeoutMS=MONGO_TIMEOUT_MS,
                socketTimeoutMS=MONGO_SOCKET_TIMEOUT_MS,
                retryWrites=True,
            )
            new_client.server_info()
            with _db_circuit_lock:
                client = new_client
                db = new_client.dry_mill
                DEMO_MODE = False
                _db_error_count = 0
                _db_error_window_start = 0.0
            print(f"[DB] CIRCUIT CLOSED — Reconectado a MongoDB en {TISA_HOST}")
            # Reiniciar el poller de datos en tiempo real
            threading.Thread(target=run_db_poll_bridge, daemon=True).start()
        except Exception as e:
            print(f"[DB] Recovery fallido: {e}")

# Arrancar hilo de recuperación al iniciar el módulo
threading.Thread(target=_run_db_recovery_loop, daemon=True).start()

offline_sim_lock = threading.Lock()
offline_sim_state: Dict[str, Any] = {
    "stats": None,
    "bins_live": None,
    "packages_history": None,
    "meta": {
        "updated_at": None,
        "pulse_count": 0,
        "recent_pieces": [],
    },
}

def load_shift_config_snapshot() -> dict:
    if os.path.exists(SHIFT_CONFIG_FILE):
        try:
            with open(SHIFT_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}

def build_offline_default_stats(now: datetime = None) -> dict:
    current = now or datetime.now()
    shift_cfg = load_shift_config_snapshot()
    potential_table = load_escuadria_potential_table()
    try:
        shift_info = get_shift_info(current)
    except Exception:
        shift_info = {
            "name": shift_cfg.get("nombre") or "Turno Simulado",
            "start": current.replace(hour=8, minute=0, second=0, microsecond=0),
            "end": current.replace(hour=17, minute=30, second=0, microsecond=0),
            "colacion_start": current.replace(hour=13, minute=0, second=0, microsecond=0),
            "colacion_end": current.replace(hour=13, minute=30, second=0, microsecond=0),
            "effective_minutes": 0.0,
            "planned_effective_minutes": 510.0,
        }

    green = safe_float(shift_cfg.get("line_fill_green_percent") or 95)
    amber = safe_float(shift_cfg.get("line_fill_amber_percent") or 80)
    if amber >= green:
        amber = 80

    return {
        "total": 0,
        "accepted_total": 0,
        "rejects": 0,
        "reject_percent": 0.0,
        "staker2_total": 0,
        "unclass_to_33": 0,
        "vol_entrada": 0.0,
        "vol_salida": 0.0,
        "trim_loss_volume": 0.0,
        "trim_loss_percent": 0.0,
        "long_entrada": 0.0,
        "long_salida": 0.0,
        "ppm_actual": 0.0,
        "yield_percent": 0.0,
        "fo_percent": 0.0,
        "fo_method": "offline_sim",
        "fo_escuadria_rows": [],
        "fo_effective_total": 0,
        "fo_expected_total": 0.0,
        "usage_percent": 0.0,
        "ritmo_percent": 0.0,
        "ritmo_real_ppm": 0.0,
        "alimentacion_maquinas_efectividad_percent": 0.0,
        "target_lpm": 140.0,
        "target_lpm_base": 140.0,
        "target_lpm_dynamic": 140.0,
        "target_lpm_program": None,
        "target_pieces_current": 0.0,
        "target_pieces_shift": 0.0,
        "productive_minutes": 0.0,
        "available_minutes": 0.0,
        "dead_time_minutes_total": 0.0,
        "dead_time_minutes_fault": 0.0,
        "dead_time_minutes_manual": 0.0,
        "dead_time_events_total": 0,
        "wood_shortage_minutes": 0.0,
        "wood_shortage_events": 0,
        "micro_gap_minutes": 0.0,
        "micro_gap_events": 0,
        "gap_events_ge_3s": 0,
        "gap_events_ge_5s": 0,
        "gap_events_ge_10s": 0,
        "nominal_gap_seconds": 0.43,
        "real_gap_threshold_seconds": 3.0,
        "top_empty_gaps": [],
        "last_effective_piece_at": None,
        "availability_percent": 0.0,
        "speed_window_seconds": 60,
        "line_effective_window_seconds": 60.0,
        "line_speed_lpm": 0.0,
        "line_avg_speed_window_seconds": 600,
        "line_avg_effective_window_seconds": 600.0,
        "line_avg_speed_lpm": 0.0,
        "line_avg_cycle_seconds": None,
        "line_avg_interval_samples": 0,
        "line_target_lpm": 140.0,
        "line_recent_pieces": 0,
        "line_target_cycle_seconds": round(60.0 / 140.0, 3),
        "line_actual_cycle_seconds": None,
        "line_material_speed_mpm": 0.0,
        "line_fill_percent": 0.0,
        "line_fill_produced_pieces": 0.0,
        "line_fill_lost_pieces": 0.0,
        "line_fill_total_opportunity": 0.0,
        "line_fill_green_percent": green,
        "line_fill_amber_percent": amber,
        "potential_source": "offline_sim",
        "lugloader_source_found": bool(potential_table.get("source_found")),
        "lugloader_source_file": potential_table.get("source_file"),
        "lugloader_warning": potential_table.get("warning"),
        "consumo_program_active": False,
        "consumo_program_item": None,
        "shift_name": shift_info.get("name"),
        "shift_start": shift_info.get("start").isoformat() if isinstance(shift_info.get("start"), datetime) else None,
        "shift_end": shift_info.get("end").isoformat() if isinstance(shift_info.get("end"), datetime) else None,
        "colacion_start": shift_info.get("colacion_start").isoformat() if isinstance(shift_info.get("colacion_start"), datetime) else None,
        "colacion_end": shift_info.get("colacion_end").isoformat() if isinstance(shift_info.get("colacion_end"), datetime) else None,
        "planned_effective_minutes": safe_float(shift_info.get("planned_effective_minutes")),
        "timestamp": current.isoformat(),
        "escuadria_mix_total_pieces": 0,
        "escuadria_coverage_percent": 0.0,
        "escuadria_mix_top": [],
    }

def build_offline_default_bins_live() -> dict:
    bins = []
    for bin_id in range(1, 34):
        status = "spare"
        sort_name = "Sin asignar"
        if bin_id == 31:
            sort_name = "Rechazos"
        elif bin_id == 32:
            sort_name = "COL"
        elif bin_id == 33:
            sort_name = "Staker 2"
        bins.append({
            "bin_id": str(bin_id),
            "pieces": 0,
            "volume_m3": 0.0,
            "fill_percentage": 0.0,
            "sort_name": sort_name,
            "status": status,
            "enabled": True,
            "products_breakdown": [],
            "percent": 0.0,
        })
    return {
        "bins": bins,
        "total_volume_m3": 0.0,
        "period": {"start": "SIMULADO", "end": "AHORA"},
    }

def build_offline_default_packages_history(limit: int = 200, mode: str = "auto") -> dict:
    now = datetime.now()
    shift_cfg = load_shift_config_snapshot()
    shift_name = shift_cfg.get("nombre") or "Turno Simulado"
    return {
        "count": 0,
        "total_pieces": 0,
        "shift_name": shift_name,
        "shift_start": now.isoformat(),
        "shift_end": now.isoformat(),
        "source_offset_hours": 0,
        "mode": str(mode or "auto"),
        "scope": "turno",
        "fallback_used": False,
        "items": [],
    }

def get_offline_sim_snapshot(limit: int = 200, mode: str = "auto") -> dict:
    with offline_sim_lock:
        stats = dict(offline_sim_state.get("stats") or build_offline_default_stats())
        bins_live = dict(offline_sim_state.get("bins_live") or build_offline_default_bins_live())
        packages_history = dict(offline_sim_state.get("packages_history") or build_offline_default_packages_history(limit=limit, mode=mode))
        packages_items = list(packages_history.get("items") or [])[:max(1, min(limit, 500))]
        packages_history["items"] = packages_items
        packages_history["count"] = len(packages_items)
        packages_history["mode"] = str(mode or packages_history.get("mode") or "auto")
        meta = dict(offline_sim_state.get("meta") or {})
        meta["recent_pieces"] = list(meta.get("recent_pieces") or [])
    return {
        "stats": stats,
        "bins_live": bins_live,
        "packages_history": packages_history,
        "meta": meta,
    }

def merge_offline_sim_state(payload: dict) -> dict:
    current = get_offline_sim_snapshot()
    stats = current["stats"]
    bins_live = current["bins_live"]
    packages_history = current["packages_history"]

    incoming_stats = payload.get("stats")
    if isinstance(incoming_stats, dict):
        stats = {**stats, **incoming_stats}

    incoming_bins_live = payload.get("bins_live")
    if isinstance(incoming_bins_live, dict):
        bins_live = {**bins_live, **incoming_bins_live}
        if isinstance(incoming_bins_live.get("bins"), list):
            bins_live["bins"] = incoming_bins_live.get("bins")

    incoming_packages = payload.get("packages_history")
    if isinstance(incoming_packages, dict):
        packages_history = {**packages_history, **incoming_packages}
        if isinstance(incoming_packages.get("items"), list):
            packages_history["items"] = incoming_packages.get("items")

    incoming_recent_pieces = payload.get("recent_pieces")
    piece_event = payload.get("piece_event") if isinstance(payload.get("piece_event"), dict) else None
    current_recent_pieces = list((current.get("meta") or {}).get("recent_pieces") or [])
    if isinstance(incoming_recent_pieces, list):
        current_recent_pieces = incoming_recent_pieces[-50:]
    if piece_event:
        current_recent_pieces.append(piece_event)
        current_recent_pieces = current_recent_pieces[-50:]

    stats.setdefault("timestamp", datetime.now().isoformat())
    packages_history.setdefault("items", [])
    packages_history["count"] = len(packages_history.get("items") or [])

    with offline_sim_lock:
        offline_sim_state["stats"] = stats
        offline_sim_state["bins_live"] = bins_live
        offline_sim_state["packages_history"] = packages_history
        offline_sim_state["meta"] = {
            "updated_at": datetime.now().isoformat(),
            "pulse_count": int((offline_sim_state.get("meta") or {}).get("pulse_count") or 0) + 1,
            "recent_pieces": current_recent_pieces,
        }

    return get_offline_sim_snapshot()

# Metadata Caching
product_catalog = {}
_catalog_last_update: float = 0.0
CATALOG_TTL_SECONDS = env_int("CATALOG_TTL_SECONDS", 300, 60, 3600)  # Recarga máx. cada 5 min

def update_product_catalog(force: bool = False):
    global product_catalog, _catalog_last_update
    if db is None:
        product_catalog = {}
        return
    now_ts = time.time()
    if not force and product_catalog and (now_ts - _catalog_last_update) < CATALOG_TTL_SECONDS:
        return  # Catálogo vigente, no recargar
    try:
        # From products collection
        new_catalog = {str(p['_id']): p for p in db.products.find()}
        # From sorts (historical)
        for s in db.sorts.find():
            for sp in s.get('products', []):
                pid = str(sp.get('_id'))
                if pid not in new_catalog:
                    new_catalog[pid] = sp
        product_catalog = new_catalog
        _catalog_last_update = time.time()
        print(f"[CATALOG] Loaded {len(product_catalog)} products.")
    except Exception as e:
        print(f"[ERROR] Product catalog failed: {e}")

# --- STOMP Bridge ---
class StompListener(stomp.ConnectionListener):
    def on_message(self, frame):
        try:
            msg = frame.body
            # Process message (usually a board ID or JSON Piece)
            # For simplicity, we broadcast the raw message to the front-end to handle
            # Or we can enrich it here.
            asyncio.run_coroutine_threadsafe(broadcast_realtime(msg), loop)
        except Exception as e:
            print(f"[STOMP] Process error: {e}")

async def broadcast_realtime(payload: str):
    """Broadcasts a payload to all live websocket clients safely."""
    with active_clients_lock:
        clients_snapshot = list(active_clients)

    disconnected = []
    for client in clients_snapshot:
        try:
            await client.send_text(payload)
        except Exception:
            disconnected.append(client)

    if disconnected:
        with active_clients_lock:
            for client in disconnected:
                if client in active_clients:
                    active_clients.remove(client)

def run_db_poll_bridge():
    """Rock-solid MongoDB real-time poller instead of relying on legacy STOMP."""
    import time
    print("[POLL] Starting MongoDB Real-Time Poller...")
    if db is None:
        print("[POLL] No DB connection. Exiting poller.")
        return
        
    try:
        last_doc = db.datalogger_products.find_one(sort=[('created_at', -1)])
        # If possible, get latest, otherwise start from now + 3h to match UTC
        last_dt = last_doc['created_at'] if last_doc else datetime.utcnow()
    except Exception as e:
        print(f"[POLL] Init error: {e}")
        switch_to_offline_sim_mode(f"poll init failed: {e}")
        return

    while True:
        try:
            time.sleep(POLL_INTERVAL_SECONDS) # Check interval configurable
            docs = list(db.datalogger_products.find({"created_at": {"$gt": last_dt}}).sort("created_at", 1))
            if docs:
                for doc in docs:
                    # Enrich payload
                    p_obj = doc.get('product', {})
                    l_obj = doc.get('length', {})
                    p_name = p_obj.get('name')
                    l_name = l_obj.get('name')
                    if p_name and l_name:
                        doc['display_name'] = f"{p_name} {l_name}"
                    elif p_name:
                        doc['display_name'] = p_name
                    else:
                        p_id = str(doc.get('product_id'))
                        doc['display_name'] = product_catalog.get(p_id, {}).get('name', 'Sin Clasificar')
                    
                    doc['display_length'] = extract_length(doc)
                    
                    # Convert to JSON and broadcast
                    payload = json.dumps({"type": "piece_update", "data": doc}, cls=BsonEncoder)
                    if loop is not None:
                        asyncio.run_coroutine_threadsafe(broadcast_realtime(payload), loop)
                
                # Advance pointer
                last_dt = docs[-1]['created_at']
        except Exception as e:
            print(f"[POLL ERROR]: {e}")
            switch_to_offline_sim_mode(f"poll runtime failed: {e}")
            return

# --- API Endpoints ---

@app.get("/api/health")
def health():
    return {"status": "online", "tisa_server": TISA_HOST}

@app.get("/api/system/runtime-status")
def get_runtime_status():
    now = datetime.now()
    quiet = is_operations_quiet_window(now)
    with raw_counter_lock:
        raw_connected = bool(raw_counter_state.get("connected"))
        raw_last_error = raw_counter_state.get("last_error")
    db_available = db is not None
    degraded_mode = DEMO_MODE or (not db_available) or (not raw_connected)
    return {
        "timestamp": now.isoformat(),
        "quiet_window": quiet,
        "quiet_window_label": "17:30-00:00",
        "line_expected_active": not quiet,
        "recommended_poll_seconds": 60 if quiet else 5,
        "db_available": db_available,
        "stomp_connected": raw_connected,
        "stomp_last_error": raw_last_error,
        "demo_mode": bool(DEMO_MODE),
        "degraded_mode": degraded_mode,
        "message": (
            "Ventana sin línea activa; se recomienda refresco lento para evitar carga innecesaria."
            if quiet
            else "Línea en ventana operativa normal."
        ),
    }

@app.get("/api/products")
def get_products():
    if db is None:
        return []
    update_product_catalog()
    # Return a clean list for the UI
    return [{"id": k, "name": v.get('name'), "width": v.get('width_nominal')} 
            for k, v in product_catalog.items()]

@app.get("/api/history")
def get_history(days: int = 1):
    try:
        if db is None:
            if DEMO_MODE:
                snapshot = get_offline_sim_snapshot()
                return json_response(list((snapshot.get("meta") or {}).get("recent_pieces") or []))
            return []
        safe_days = max(1, min(days, 30))
        start_dt = datetime.now() - timedelta(days=safe_days)
        query = {"created_at": {"$gte": start_dt}}
        recs = []
        update_product_catalog()
        for doc in db.datalogger_products.find(query).sort("created_at", -1).limit(100):
            # Normalizar campos para el frontend
            doc['display_length'] = extract_length(doc)
            
            # Recuperar nombre del producto (Tisa Style: Product Name + Length Name)
            p_obj = doc.get('product', {})
            l_obj = doc.get('length', {})
            p_name = p_obj.get('name')
            l_name = l_obj.get('name')
            
            if p_name and l_name:
                doc['display_name'] = f"{p_name} {l_name}"
            elif p_name:
                doc['display_name'] = p_name
            else:
                # Fallback al catálogo si no hay objeto embebido
                p_id = str(doc.get('product_id'))
                p_info = product_catalog.get(p_id, {})
                doc['display_name'] = p_info.get('name', 'Sin Clasificar')
            
            recs.append(doc)
        return json_response(recs)
    except Exception as e:
        print(f"[API ERROR] /api/history: {e}")
        return json_response({"error": str(e)})

@app.get("/api/packages/shift-history")
def get_packages_shift_history(limit: int = 200, mode: str = "auto"):
    """Returns evacuated packages history from shift start to now with product detail."""
    try:
        if db is None:
            if DEMO_MODE:
                return json_response(get_offline_sim_snapshot(limit=limit, mode=mode).get("packages_history"))
            return JSONResponse(status_code=503, content={"error": "Database unavailable"})

        safe_limit = max(1, min(limit, 500))
        mode_normalized = str(mode or "auto").strip().lower()
        if mode_normalized not in {"auto", "shift", "historical"}:
            mode_normalized = "auto"

        now = datetime.now()
        shift_info = get_shift_info(now)

        shift_start = shift_info["start"]
        shift_end = shift_info["end"]
        calc_end = min(now, shift_end)

        shift_key = (
            str(shift_info.get("name")),
            shift_start.isoformat() if isinstance(shift_start, datetime) else str(shift_start),
            shift_end.isoformat() if isinstance(shift_end, datetime) else str(shift_end),
            safe_limit,
            mode_normalized,
        )
        now_ts = time.time()
        with shift_history_cache_lock:
            if (
                shift_history_cache.get("payload") is not None
                and shift_history_cache.get("key") == shift_key
                and (now_ts - float(shift_history_cache.get("ts") or 0.0)) < SHIFT_HISTORY_CACHE_TTL_SECONDS
            ):
                return json_response(shift_history_cache.get("payload"))

        source_offset_hours = UTC_OFFSET_HOURS
        try:
            latest_product = db.datalogger_products.find_one(sort=[("created_at", -1)])
            latest_created = (latest_product or {}).get("created_at")
            if isinstance(latest_created, datetime):
                inferred = int(round((latest_created - now).total_seconds() / 3600.0))
                if 0 <= inferred <= 8:
                    source_offset_hours = inferred
        except Exception:
            pass

        utc_start = shift_start + timedelta(hours=source_offset_hours)
        utc_end = calc_end + timedelta(hours=source_offset_hours)

        shift_query = {
            "$or": [
                {"created_at": {"$gte": utc_start, "$lte": utc_end}},
                {"timestamp": {"$gte": utc_start, "$lte": utc_end}},
            ]
        }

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
            grade_obj = p_obj.get("grade") or {}
            grade_name = grade_obj.get("name")
            if grade_name not in (None, "", "x", "X"):
                return str(grade_name)

            sensors = doc.get("sensors") or {}
            g_sensor = sensors.get("grading_sensor") or {}
            g_mark = g_sensor.get("mark_id")
            if g_mark is not None:
                mapped = grade_map.get(str(g_mark))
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
                    cant = int(safe_float(p.get("cant")))
                    package_pieces += cant

                    pname = str(
                        p.get("name")
                        or (p.get("product") or {}).get("name")
                        or "Sin nombre"
                    )
                    length_obj = p.get("length") or {}
                    length_mm = safe_float(length_obj.get("nominal") or length_obj.get("value"))
                    p_grade = (
                        (p.get("grade") or {}).get("name")
                        or p.get("grade_name")
                        or "-"
                    )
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
            # 1) Agregación: todos los package_ids del turno con flag si tienen evacuate=True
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
            agg_results = list(db.datalogger_products.aggregate(agg_pipeline, allowDiskUse=True))
            if not agg_results:
                return [], 0

            # 2) package_ids actualmente activos en bin_statuses (aún no descargados)
            active_pkg_ids = set()
            for bin_doc in db.bin_statuses.find({}, {"package_id": 1}):
                pid = bin_doc.get("package_id")
                if pid and pid > 0:
                    active_pkg_ids.add(pid)

            # 3) Discharged = aparecieron en el turno y ya NO están activos
            #    Auto = tenían evacuate=True; Manual = no tenían evacuate=True
            pkg_discharge_type = {}
            for r in agg_results:
                pid = r["_id"]
                if pid in active_pkg_ids:
                    continue  # Aún está activo, no descargado
                pkg_discharge_type[pid] = "auto" if r.get("has_evacuate") is True else "manual"

            package_ids = list(pkg_discharge_type.keys())[:row_limit]
            if not package_ids:
                return [], 0

            # 2) Traer todas las piezas del turno para esos paquetes y construir detalle
            details_query = {
                "created_at": {"$gte": utc_s, "$lte": utc_e},
                "package_id": {"$in": package_ids},
            }
            detail_docs = db.datalogger_products.find(details_query).sort("created_at", -1)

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
                length_mm = safe_float(length_obj.get("nominal") or length_obj.get("value"))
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
            history_cursor = db.datalogger_packages.find({}).sort("created_at", -1).limit(safe_limit)
            rows, total_pieces = build_rows_from_packages_docs(history_cursor)
            scope_label = "historico"
        else:
            rows, total_pieces = build_rows_from_shift_products(utc_start, utc_end, safe_limit)

            # Modo auto: si turno actual no tiene datos, usar histórico.
            if mode_normalized == "auto" and len(rows) == 0:
                fallback_cursor = db.datalogger_packages.find({}).sort("created_at", -1).limit(safe_limit)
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
        with shift_history_cache_lock:
            shift_history_cache["ts"] = time.time()
            shift_history_cache["key"] = shift_key
            shift_history_cache["payload"] = response_payload
        return json_response(response_payload)
    except Exception as e:
        print(f"[API ERROR] /api/packages/shift-history: {e}")
        switch_to_offline_sim_mode(f"packages shift-history failed: {e}")
        return json_response(get_offline_sim_snapshot(limit=limit, mode=mode).get("packages_history"))

def get_shift_info(now: datetime):
    """Calculates boundaries and effective minutes based on operator's config."""
    config = {
        "nombre": "Turno 1",
        "inicio": "08:00",
        "termino": "20:00",
        "colacion": "13:00",
        "line_fill_green_percent": 95,
        "line_fill_amber_percent": 80,
    }
    if os.path.exists(SHIFT_CONFIG_FILE):
        try:
            with open(SHIFT_CONFIG_FILE, "r") as f:
                config.update(json.load(f))
        except: pass

    # Si no existen umbrales en el turno activo, usa los del preset del turno.
    try:
        presets = load_shift_presets()
        p = presets.get(str(config.get("nombre", "")).strip()) or {}
        if "line_fill_green_percent" not in config:
            config["line_fill_green_percent"] = p.get("line_fill_green_percent", 95)
        if "line_fill_amber_percent" not in config:
            config["line_fill_amber_percent"] = p.get("line_fill_amber_percent", 80)
    except Exception:
        pass

    try:
        line_fill_green_percent = float(config.get("line_fill_green_percent", 95))
    except (TypeError, ValueError):
        line_fill_green_percent = 95.0
    try:
        line_fill_amber_percent = float(config.get("line_fill_amber_percent", 80))
    except (TypeError, ValueError):
        line_fill_amber_percent = 80.0
    if line_fill_green_percent <= 0 or line_fill_green_percent > 200:
        line_fill_green_percent = 95.0
    if line_fill_amber_percent < 0 or line_fill_amber_percent >= line_fill_green_percent:
        line_fill_amber_percent = 80.0

    try:
        sh, sm = map(int, config["inicio"].split(":"))
        eh, em = map(int, config["termino"].split(":"))
        ch, cm = map(int, config["colacion"].split(":"))
    except:
        sh, sm, eh, em, ch, cm = 8, 0, 20, 0, 13, 0

    shift_start = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
    shift_end = now.replace(hour=eh, minute=em, second=0, microsecond=0)
    colacion_start = now.replace(hour=ch, minute=cm, second=0, microsecond=0)

    # Wrap around logic (Night shift e.g. 20:00 to 08:00)
    if shift_end <= shift_start:
        if now < shift_end:
            shift_start -= timedelta(days=1)
        else:
            shift_end += timedelta(days=1)

    if colacion_start < shift_start:
        colacion_start += timedelta(days=1)
    
    colacion_end = colacion_start + timedelta(minutes=30) # 30 min colacion

    scheduled_minutes = max(0.0, (shift_end - shift_start).total_seconds() / 60.0)
    planned_effective_minutes = max(0.0, scheduled_minutes - 30.0)

    # Effective minutes calculation
    calc_end = min(now, shift_end)
    calc_end = max(calc_end, shift_start)
    
    elapsed_minutes = (calc_end - shift_start).total_seconds() / 60.0
    
    if calc_end > colacion_start:
        if calc_end < colacion_end:
            elapsed_minutes = (colacion_start - shift_start).total_seconds() / 60.0
        else:
            elapsed_minutes -= 30.0
            
    return {
        "name": config.get("nombre", "Turno 1"),
        "start": shift_start,
        "end": shift_end,
        "colacion_start": colacion_start,
        "colacion_end": colacion_end,
        "scheduled_minutes": scheduled_minutes,
        "planned_effective_minutes": planned_effective_minutes,
        "effective_minutes": max(0.0, elapsed_minutes),
        "line_fill_green_percent": line_fill_green_percent,
        "line_fill_amber_percent": line_fill_amber_percent,
    }


def parse_int_set_env(name: str) -> set:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return set()
    values = set()
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            values.add(int(token))
        except ValueError:
            continue
    return values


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
    if db is None:
        return stats

    cursor = db.dead_times.find(
        {"timestamp": {"$gte": utc_start, "$lte": utc_end}},
        {"_id": 0, "type": 1, "reason": 1, "duration": 1},
    )
    for event in cursor:
        stats["events_total"] += 1

        duration_sec = max(0.0, safe_float(event.get("duration")))
        duration_min = duration_sec / 60.0
        stats["total_minutes"] += duration_min

        event_type = int(safe_float(event.get("type")))

        if event_type == 2:
            stats["events_manual"] += 1
            stats["manual_minutes"] += duration_min
        else:
            stats["events_fault"] += 1
            stats["fault_minutes"] += duration_min

    return stats


def get_empty_line_stats(piece_timestamps: list, target_lpm: float, utc_start: datetime = None, utc_end: datetime = None, colacion_start: datetime = None, colacion_end: datetime = None) -> dict:
    """
    Calculate wood shortage (falta de madera) gaps between pieces.
    Excludes gaps that occur during:
    - Manual stops (type=2 in line_infos)
    - Faults (type=1 in line_infos)  
    - Colación (break time)
    """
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

    # Build list of time periods to exclude (stops and colación)
    excluded_periods = []
    
    # Add colación period if provided
    if colacion_start and colacion_end:
        excluded_periods.append((colacion_start, colacion_end))
    
    # Add manual stops and faults from line_infos (type=1 fault, type=2 manual)
    if db and utc_start and utc_end:
        try:
            # Query line_infos for stops during this period
            cursor = db.line_infos.find(
                {
                    "timestamp": {"$gte": utc_start, "$lte": utc_end},
                    "type": {"$in": [1, 2]}  # 1=fault, 2=manual stop
                },
                {"timestamp": 1, "type": 1}
            ).sort("timestamp", 1)
            
            # Merge consecutive stops into periods
            current_period_start = None
            for doc in cursor:
                ts = doc.get("timestamp")
                if ts:
                    if current_period_start is None:
                        current_period_start = ts
                    # Note: We don't have stop_end in line_infos, so we'll use a conservative 5-minute window
                    # This will be refined if we have more precise stop times
            
            # For now, we'll collect individual stop times and mark windows around them
            cursor = db.line_infos.find(
                {
                    "timestamp": {"$gte": utc_start, "$lte": utc_end},
                    "type": {"$in": [1, 2]}
                },
                {"timestamp": 1}
            )
            stop_times = [doc.get("timestamp") for doc in cursor if doc.get("timestamp")]
            
            # Create exclusion windows: 2 seconds before and 5 seconds after each stop
            for stop_time in stop_times:
                excluded_periods.append((
                    stop_time - timedelta(seconds=2),
                    stop_time + timedelta(seconds=5)
                ))
        except Exception as e:
            # If query fails, continue without excluding stops
            pass

    def is_in_excluded_period(timestamp):
        """Check if a timestamp falls within any excluded period"""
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
        # Skip if gap occurs during a stop or colación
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


MACRO_CEPI_DEFAULTS = {
    "tiempo_evac_seg": 30.0,                  # Parametros CEPI!C6
    "tiempo_interv_seg": 40.0,                # Parametros CEPI!C7
    "tiempo_layer_base_seg": 5.0,             # Parametros CEPI!C8
    "factor_turno_t1": 0.8,                   # Parametros CEPI!C17
    "factor_turno_std": 0.9,                  # Parametros CEPI!C9
    "alto_stacker_mm": 1100.0,                # Parametros CEPI!C13
    "ancho_stacker_mm": 1200.0,               # Parametros CEPI!C12
    "clasificacion_lpm": 140.0,               # Parametros CEPI!C14*C15
    "trimmer1_ref_width_mm": 120.0,           # Calibrable
    "trimmer2_threshold_thickness_mm": 25.0,  # Calibrable
    "trimmer2_low_thickness_mm": 25.0,        # Calibrable
    "trimmer2_high_thickness_mm": 32.0,       # Calibrable
    "trimmer_max_lpm": 170.0,                 # Calibrable
    "long_piece_penalty_start_mm": 4500.0,    # Calibrable
    "long_piece_penalty_min_factor": 0.65,    # Calibrable
    "stacker1_share_percent": 65.0,           # % piezas a Stacker 1
    "stacker1_derating_factor": 0.8,          # 80% capacidad potencial
    "stacker2_derating_factor": 1.0,          # Factor capacidad Stacker 2
    "ancho_factor_cepillado": 1.0,            # Ajuste de ancho salida para cepillado
    "ancho_factor_rgh": 1.0,                  # Ajuste de ancho salida para RGH
    "ancho_factor_default": 1.0,              # Ajuste ancho para casos no clasificados
    "belt_transit_seconds": 45.0,             # Segundos de tránsito belt lug→sorter (offset inicio conteo piezas)
}


def _normalize_fo_restricciones_config(raw: dict) -> dict:
    cfg = dict(MACRO_CEPI_DEFAULTS)
    if not isinstance(raw, dict):
        return cfg

    for key, default_val in MACRO_CEPI_DEFAULTS.items():
        value = raw.get(key, default_val)
        cfg[key] = safe_float(value)

    cfg["tiempo_evac_seg"] = max(0.1, cfg["tiempo_evac_seg"])
    cfg["tiempo_interv_seg"] = max(0.1, cfg["tiempo_interv_seg"])
    cfg["tiempo_layer_base_seg"] = max(0.1, cfg["tiempo_layer_base_seg"])
    cfg["factor_turno_t1"] = max(0.2, cfg["factor_turno_t1"])
    cfg["factor_turno_std"] = max(0.2, cfg["factor_turno_std"])
    cfg["alto_stacker_mm"] = max(100.0, cfg["alto_stacker_mm"])
    cfg["ancho_stacker_mm"] = max(100.0, cfg["ancho_stacker_mm"])
    cfg["clasificacion_lpm"] = max(1.0, min(LINE_MAX_LPM, cfg["clasificacion_lpm"]))
    cfg["trimmer1_ref_width_mm"] = max(20.0, cfg["trimmer1_ref_width_mm"])
    cfg["trimmer2_threshold_thickness_mm"] = max(1.0, cfg["trimmer2_threshold_thickness_mm"])
    cfg["trimmer2_low_thickness_mm"] = max(1.0, cfg["trimmer2_low_thickness_mm"])
    cfg["trimmer2_high_thickness_mm"] = max(cfg["trimmer2_low_thickness_mm"], cfg["trimmer2_high_thickness_mm"])
    cfg["trimmer_max_lpm"] = max(1.0, min(LINE_MAX_LPM, cfg["trimmer_max_lpm"]))
    cfg["long_piece_penalty_start_mm"] = max(1000.0, cfg["long_piece_penalty_start_mm"])
    cfg["long_piece_penalty_min_factor"] = max(0.1, min(1.0, cfg["long_piece_penalty_min_factor"]))
    cfg["stacker1_share_percent"] = max(0.0, min(100.0, cfg["stacker1_share_percent"]))
    cfg["stacker1_derating_factor"] = max(0.1, min(1.5, cfg["stacker1_derating_factor"]))
    cfg["stacker2_derating_factor"] = max(0.1, min(1.5, cfg["stacker2_derating_factor"]))
    cfg["ancho_factor_cepillado"] = max(0.5, min(1.5, cfg["ancho_factor_cepillado"]))
    cfg["ancho_factor_rgh"] = max(0.5, min(1.5, cfg["ancho_factor_rgh"]))
    cfg["ancho_factor_default"] = max(0.5, min(1.5, cfg["ancho_factor_default"]))
    cfg["belt_transit_seconds"] = max(0.0, min(300.0, cfg.get("belt_transit_seconds", 45.0)))

    return cfg


def load_fo_restricciones_config() -> dict:
    if not os.path.exists(FO_RESTRICCIONES_CONFIG_FILE):
        cfg = dict(MACRO_CEPI_DEFAULTS)
        try:
            with open(FO_RESTRICCIONES_CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        return cfg

    try:
        with open(FO_RESTRICCIONES_CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return _normalize_fo_restricciones_config(raw)
    except Exception:
        return dict(MACRO_CEPI_DEFAULTS)


def _safe_piece_dims_for_restriction(doc: dict):
    p = doc.get("product") or {}
    s = doc.get("sensors") or {}

    t_nom = safe_float(p.get("thickness_nominal") or p.get("thickness") or s.get("thickness_sensor", {}).get("value"))
    w_nom = safe_float(p.get("width_nominal") or p.get("width"))
    w_sensor = safe_float(s.get("width_sensor", {}).get("value"))

    l_in = safe_float(doc.get("measured_length") or s.get("length_sensor", {}).get("value"))
    len_obj = doc.get("length") or {}
    l_out = safe_float(len_obj.get("nominal") or len_obj.get("value") or l_in)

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

    esc_key = extract_escuadria_from_name(prod_name)
    if not esc_key:
        esc_key = normalize_escuadria_key(t_nom, w_base)

    return {
        "thickness_mm": t_nom,
        "width_mm": w_base,
        "length_mm": max(0.0, l_out),
        "escuadria_key": esc_key,
        "process_type": process_type,
    }


def _piece_restriction_components(spec: dict, potential_table: dict, turno_name: str = "", params: dict = None) -> dict:
    params = params or MACRO_CEPI_DEFAULTS

    espesor = max(1.0, safe_float(spec.get("thickness_mm")))
    ancho_raw = max(1.0, safe_float(spec.get("width_mm")))
    process_type = str(spec.get("process_type") or "default").lower()
    if process_type == "cepillado":
        ancho_factor = safe_float(params.get("ancho_factor_cepillado"))
    elif process_type == "rgh":
        ancho_factor = safe_float(params.get("ancho_factor_rgh"))
    else:
        ancho_factor = safe_float(params.get("ancho_factor_default"))
    ancho = max(1.0, ancho_raw * max(0.5, ancho_factor))
    largo = max(0.0, safe_float(spec.get("length_mm")))
    esc_key = spec.get("escuadria_key") or normalize_escuadria_key(espesor, ancho)

    # Aproximacion TISA (sin SAP): bloque de stacker/evacuacion equivalente por pieza.
    piezas_alto = max(1.0, float(int(params["alto_stacker_mm"] // espesor)))
    piezas_ancho = max(1.0, float(int(params["ancho_stacker_mm"] // ancho)))
    piezas_x_lote = max(1.0, piezas_alto * piezas_ancho)
    n_layers = 1.0 / piezas_ancho

    turno_txt = str(turno_name or "").lower()
    factor_turno = params["factor_turno_t1"] if ("1" in turno_txt or "t1" in turno_txt) else params["factor_turno_std"]
    factor_turno = max(0.2, factor_turno)

    tiempo_layer_seg = n_layers * (params["tiempo_layer_base_seg"] / factor_turno)
    tiempo_interv_evac_seg = (params["tiempo_interv_seg"] + params["tiempo_evac_seg"]) / piezas_x_lote
    tpo_total_seg = max(0.05, tiempo_layer_seg + tiempo_interv_evac_seg)
    stacker_pack_lpm_base = min(LINE_MAX_LPM, max(1.0, 60.0 / tpo_total_seg))

    # Ajuste de capacidad stacker por distribución de piezas y despotenciamiento.
    # Ejemplo esperado por modelo: 65% a Stacker1 con 80% de capacidad.
    st1_share = max(0.0, min(1.0, safe_float(params.get("stacker1_share_percent")) / 100.0))
    st2_share = max(0.0, 1.0 - st1_share)
    st1_derate = max(0.1, safe_float(params.get("stacker1_derating_factor")))
    st2_derate = max(0.1, safe_float(params.get("stacker2_derating_factor")))
    stacker_capacity_factor = (st1_share * st1_derate) + (st2_share * st2_derate)
    stacker_pack_lpm = min(LINE_MAX_LPM, max(1.0, stacker_pack_lpm_base * stacker_capacity_factor))

    base_lpm = round_lpm(potential_table.get("base_lpm") or 140)
    lug_loader_lpm, _ = calc_potential_lpm_for_escuadria(esc_key, potential_table, base_lpm)

    # Trimmer 1: aproximado por espesor y castigo por largos > 4.5 m.
    tr1_key = normalize_escuadria_key(espesor, safe_float(params.get("trimmer1_ref_width_mm")))
    trimmer1_lpm, _ = calc_potential_lpm_for_escuadria(tr1_key, potential_table, base_lpm)
    penalty_start = max(1000.0, safe_float(params.get("long_piece_penalty_start_mm")))
    penalty_floor = max(0.1, min(1.0, safe_float(params.get("long_piece_penalty_min_factor"))))
    if largo > penalty_start:
        trimmer1_lpm *= max(penalty_floor, min(1.0, penalty_start / largo))
    trimmer1_lpm = min(safe_float(params.get("trimmer_max_lpm")), max(1.0, trimmer1_lpm))

    # Trimmer 2: aproximado por ancho de salida (tabla en planilla separa por espesor).
    tr2_threshold = safe_float(params.get("trimmer2_threshold_thickness_mm"))
    tr2_low = safe_float(params.get("trimmer2_low_thickness_mm"))
    tr2_high = safe_float(params.get("trimmer2_high_thickness_mm"))
    tr2_thickness = tr2_low if espesor <= tr2_threshold else tr2_high
    tr2_key = normalize_escuadria_key(tr2_thickness, ancho)
    trimmer2_lpm, _ = calc_potential_lpm_for_escuadria(tr2_key, potential_table, base_lpm)
    trimmer2_lpm = min(safe_float(params.get("trimmer_max_lpm")), max(1.0, trimmer2_lpm))

    clasificacion_lpm = min(LINE_MAX_LPM, max(1.0, safe_float(params["clasificacion_lpm"])))

    components = {
        "stacker_pack_lpm": float(stacker_pack_lpm),
        "clasificacion_lpm": float(clasificacion_lpm),
        "trimmer1_lpm": float(trimmer1_lpm),
        "trimmer2_lpm": float(trimmer2_lpm),
        "lug_loader_lpm": float(lug_loader_lpm),
    }

    ordered = sorted(components.items(), key=lambda item: (item[1], item[0]))
    bottleneck, restriction_lpm = ordered[0]
    restriction_lpm = max(1.0, min(LINE_MAX_LPM, float(restriction_lpm)))
    potential_minutes = 1.0 / restriction_lpm

    return {
        "restriction_lpm": restriction_lpm,
        "potential_minutes": potential_minutes,
        "bottleneck": bottleneck,
        "components": components,
    }


def calc_tisa_multirestriction_fo(piece_specs: list, potential_table: dict, turno_name: str = "", params: dict = None) -> dict:
    params = _normalize_fo_restricciones_config(params or MACRO_CEPI_DEFAULTS)
    out = {
        "pieces_evaluated": 0,
        "potential_minutes_total": 0.0,
        "restriction_lpm_avg": 0.0,
        "bottleneck_counts": {
            "stacker_pack_lpm": 0,
            "clasificacion_lpm": 0,
            "trimmer1_lpm": 0,
            "trimmer2_lpm": 0,
            "lug_loader_lpm": 0,
        },
        "component_means": {
            "stacker_pack_lpm": 0.0,
            "clasificacion_lpm": 0.0,
            "trimmer1_lpm": 0.0,
            "trimmer2_lpm": 0.0,
            "lug_loader_lpm": 0.0,
        },
    }
    if not piece_specs:
        return out

    sum_restriction = 0.0
    sum_components = {
        "stacker_pack_lpm": 0.0,
        "clasificacion_lpm": 0.0,
        "trimmer1_lpm": 0.0,
        "trimmer2_lpm": 0.0,
        "lug_loader_lpm": 0.0,
    }

    for spec in piece_specs:
        row = _piece_restriction_components(spec, potential_table, turno_name, params=params)
        out["pieces_evaluated"] += 1
        out["potential_minutes_total"] += row["potential_minutes"]
        sum_restriction += row["restriction_lpm"]
        out["bottleneck_counts"][row["bottleneck"]] = out["bottleneck_counts"].get(row["bottleneck"], 0) + 1
        for key, value in row["components"].items():
            sum_components[key] = sum_components.get(key, 0.0) + safe_float(value)

    n = max(1, out["pieces_evaluated"])
    out["restriction_lpm_avg"] = sum_restriction / n
    for key in out["component_means"].keys():
        out["component_means"][key] = sum_components.get(key, 0.0) / n

    return out

@app.get("/api/config/fo-restricciones")
def get_fo_restricciones_config():
    return load_fo_restricciones_config()

@app.get("/api/config/shift")
def get_shift_config():
    if os.path.exists(SHIFT_CONFIG_FILE):
        with open(SHIFT_CONFIG_FILE, "r") as f:
            return json.load(f)
    return {}

@app.post("/api/config/shift")
async def save_shift_config(request: Request):
    data = await request.json()

    required_fields = ["nombre", "inicio", "termino", "colacion", "supervisor", "operador"]
    missing = [f for f in required_fields if f not in data or data.get(f) in [None, ""]]
    if missing:
        return JSONResponse(status_code=400, content={"error": f"Missing required fields: {', '.join(missing)}"})

    inicio = parse_hhmm_or_none(data.get("inicio"))
    termino = parse_hhmm_or_none(data.get("termino"))
    colacion = parse_hhmm_or_none(data.get("colacion"))
    if inicio is None or termino is None or colacion is None:
        return JSONResponse(status_code=400, content={"error": "inicio, termino y colacion deben tener formato HH:MM"})

    line_fill_green_percent = data.get("line_fill_green_percent", 95)
    line_fill_amber_percent = data.get("line_fill_amber_percent", 80)
    try:
        line_fill_green_percent = float(line_fill_green_percent)
        line_fill_amber_percent = float(line_fill_amber_percent)
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"error": "Umbrales de llenado deben ser numéricos"})
    if line_fill_green_percent <= 0 or line_fill_green_percent > 200:
        return JSONResponse(status_code=400, content={"error": "Umbral verde debe estar entre 0 y 200"})
    if line_fill_amber_percent < 0 or line_fill_amber_percent >= line_fill_green_percent:
        return JSONResponse(status_code=400, content={"error": "Umbral ámbar debe ser >= 0 y menor al verde"})

    data["supervisor"] = str(data.get("supervisor", "")).strip()
    data["operador"] = str(data.get("operador", "")).strip()
    if not data["supervisor"] or not data["operador"]:
        return JSONResponse(status_code=400, content={"error": "supervisor y operador son requeridos"})

    data["line_fill_green_percent"] = line_fill_green_percent
    data["line_fill_amber_percent"] = line_fill_amber_percent

    with open(SHIFT_CONFIG_FILE, "w") as f:
        json.dump(data, f)
    return {"status": "ok"}

@app.post("/api/indicadores/shift-history/archive")
async def archive_indicadores_shift_history(request: Request):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"error": "Payload inválido"})
        return archive_indicadores_shift_payload(payload)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"No se pudo archivar el turno: {str(e)}"})

@app.get("/api/indicadores/shift-history")
def list_indicadores_shift_history(limit: int = 50):
    safe_limit = max(1, min(limit, 500))
    init_indicadores_history_db()
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT id, shift_signature, shift_date, shift_name, shift_start, shift_end,
                   colacion, supervisor, operador, total_programs, total_rows,
                   total_pieces, archived_at, source
            FROM indicadores_shift_history
            ORDER BY id DESC
            LIMIT ?
            """,
            (safe_limit,)
        ).fetchall()
        return {"status": "ok", "items": [dict(row) for row in rows]}
    finally:
        conn.close()


def _minutes_between_hhmm(start_hhmm: str, end_hhmm: str, colacion_minutes: int = 30) -> int:
    """Calcula minutos programados para un turno, descontando colación por defecto."""
    s = hhmm_to_minutes(start_hhmm)
    e = hhmm_to_minutes(end_hhmm)
    if s is None or e is None:
        return 0
    if e <= s:
        e += 1440
    total = max(0, e - s - int(colacion_minutes or 0))
    return int(total)


@app.get("/api/turnos/tabla")
def get_turnos_tabla(fecha: str = None, bucket_minutes: int = 10, limit: int = 200):
    """
    Tablero histórico por turno (estilo tabla Arauco):
    consolida indicadores archivados + velocidad real/potencial por fecha y turno.
    """
    VALID_BUCKETS = {1, 10, 30, 60}
    if bucket_minutes not in VALID_BUCKETS:
        return JSONResponse(status_code=400, content={"error": f"bucket_minutes debe ser uno de {sorted(VALID_BUCKETS)}"})

    if fecha is not None:
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "fecha debe tener formato YYYY-MM-DD"})

    safe_limit = max(1, min(limit, 500))

    init_indicadores_history_db()
    init_speed_history_db()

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
            minutos = _minutes_between_hhmm(start_hhmm, end_hhmm)

            speed = speed_map.get((shift_date, shift_name), {})
            real_avg = round(safe_float(speed.get("real_lpm_avg")), 2)
            pot_avg = round(safe_float(speed.get("potential_lpm_avg")), 2)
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
                "expected_pieces": round(safe_float(speed.get("expected_total")), 1),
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


@app.get("/api/turnos/tabla/{history_id}/detail")
def get_turno_tabla_detail(history_id: int, bucket_minutes: int = 10):
    """Detalle de un turno archivado con payload completo y serie de velocidad del mismo turno."""
    VALID_BUCKETS = {1, 10, 30, 60}
    if bucket_minutes not in VALID_BUCKETS:
        return JSONResponse(status_code=400, content={"error": f"bucket_minutes debe ser uno de {sorted(VALID_BUCKETS)}"})

    init_indicadores_history_db()
    init_speed_history_db()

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
                   pieces_count, expected_pieces, created_at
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

        real_vals = [safe_float(i.get("real_lpm")) for i in speed_items if safe_float(i.get("real_lpm")) > 0]
        pot_vals = [safe_float(i.get("potential_lpm")) for i in speed_items if safe_float(i.get("potential_lpm")) > 0]
        real_avg = round(sum(real_vals) / len(real_vals), 2) if real_vals else 0.0
        pot_avg = round(sum(pot_vals) / len(pot_vals), 2) if pot_vals else 0.0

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
                "expected_total": round(sum(safe_float(i.get("expected_pieces") or 0) for i in speed_items), 1),
            },
            "speed_items": speed_items,
            "indicadores_payload": payload,
        }
    finally:
        conn.close()


def _resolve_shift_window_for_fecha(fecha: str = None) -> dict:
    """Resuelve ventana local/UTC del turno actual o de una fecha específica."""
    now_local = datetime.now()
    if fecha:
        day_local = datetime.strptime(fecha, "%Y-%m-%d")
    else:
        day_local = datetime(now_local.year, now_local.month, now_local.day)

    is_today = day_local.date() == now_local.date()
    ref_local = now_local if is_today else (day_local + timedelta(hours=23, minutes=59))
    shift_info = get_shift_info(ref_local)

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
    item = _get_active_consumo_item_at_local_time(local_ts, program_items, potential_table)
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


@app.get("/api/turno/dead-times-auto")
def get_turno_dead_times_auto(fecha: str = None, limit: int = 600):
    """
    Registro automático de detenciones del turno:
    - dead_times Mongo (manual/falla)
    - eventos de sin madera detectados por brechas entre piezas válidas
    Se enlaza cada evento con turno y programa activo por horario.
    """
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

    if db is None:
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

    program = load_consumo_program()
    potential_table = load_escuadria_potential_table()
    program_items = [i for i in (program.get("items") or []) if i.get("activo", True)]

    events = []
    excluded_periods = [(colacion_start_utc, colacion_end_utc)]

    # 1) Detenciones manuales/falla declaradas en Mongo dead_times
    dead_cursor = db.dead_times.find(
        {"timestamp": {"$gte": utc_start, "$lte": utc_end}},
        {"_id": 0, "timestamp": 1, "duration": 1, "type": 1, "reason": 1},
    ).sort("timestamp", 1)

    dead_idx = 0
    for ev in dead_cursor:
        ts_utc = ev.get("timestamp")
        duration_sec = max(0.0, safe_float(ev.get("duration") or 0.0))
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

        ev_type_num = int(safe_float(ev.get("type") or 0))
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

    # 2) Sin madera automático: brechas reales entre piezas válidas, excluyendo colación y paros declarados.
    pieces_cursor = db.datalogger_products.find(
        {
            "created_at": {"$gte": utc_start, "$lte": utc_end},
            "reject": {"$ne": True},
            "stop": {"$ne": True},
        },
        {"_id": 0, "created_at": 1},
    ).sort("created_at", 1)
    piece_ts = [d.get("created_at") for d in pieces_cursor if isinstance(d.get("created_at"), datetime)]

    target_lpm = max(1.0, safe_float((get_active_consumo_program(window["effective_end"], potential_table) or {}).get("potencial_mix_lpm") or 140.0))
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

    sum_fault = sum(safe_float(e.get("minutes")) for e in events if e.get("event_type") == "falla")
    sum_manual = sum(safe_float(e.get("minutes")) for e in events if e.get("event_type") == "manual")
    sum_empty = sum(safe_float(e.get("minutes")) for e in events if e.get("event_type") == "sin_madera")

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


@app.get("/api/turno/lotes-evacuados")
def get_turno_lotes_evacuados(fecha: str = None, limit: int = 300):
    """
    Lotes evacuados del turno, con bin exacto descargado y clasificación Stacker 1/2.
    """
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

    if db is None:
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

    program = load_consumo_program()
    potential_table = load_escuadria_potential_table()
    program_items = [i for i in (program.get("items") or []) if i.get("activo", True)]

    # Paquetes del turno con último bin y cantidad de piezas.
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
    grouped = list(db.datalogger_products.aggregate(pipeline, allowDiskUse=True))

    # Paquetes aún activos (aún no descargados) en bin_statuses.
    active_pkg_ids = set()
    for d in db.bin_statuses.find({}, {"package_id": 1}):
        pid = d.get("package_id")
        if pid and pid > 0:
            active_pkg_ids.add(pid)

    items = []
    for row in grouped:
        package_id = row.get("_id")
        if package_id in active_pkg_ids:
            continue

        bin_id = int(safe_float(row.get("last_bin") or 0))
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
            "pieces_total": int(safe_float(row.get("pieces") or 0)),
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

@app.get("/api/config/staff")
def get_staff_config():
    return load_staff_config()

@app.post("/api/config/staff/add")
async def add_staff_member(request: Request):
    try:
        data = await request.json()
        role = str(data.get("role", "")).strip().lower()
        name = str(data.get("name", "")).strip()

        if role not in ["supervisor", "operador"]:
            return JSONResponse(status_code=400, content={"error": "role debe ser 'supervisor' u 'operador'"})
        if not name:
            return JSONResponse(status_code=400, content={"error": "name es requerido"})

        staff = load_staff_config()
        key = "supervisores" if role == "supervisor" else "operadores"
        if any(str(v).strip().lower() == name.lower() for v in staff.get(key, [])):
            return JSONResponse(status_code=400, content={"error": f"{role} ya existe"})

        staff[key].append(name)
        save_staff_config(staff)
        return {"status": "ok", "staff": load_staff_config()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando personal: {str(e)}"})

@app.post("/api/config/staff/remove")
async def remove_staff_member(request: Request):
    try:
        data = await request.json()
        role = str(data.get("role", "")).strip().lower()
        name = str(data.get("name", "")).strip()

        if role not in ["supervisor", "operador"]:
            return JSONResponse(status_code=400, content={"error": "role debe ser 'supervisor' u 'operador'"})
        if not name:
            return JSONResponse(status_code=400, content={"error": "name es requerido"})

        staff = load_staff_config()
        key = "supervisores" if role == "supervisor" else "operadores"
        before = len(staff.get(key, []))
        staff[key] = [v for v in staff.get(key, []) if str(v).strip().lower() != name.lower()]
        if len(staff[key]) == before:
            return JSONResponse(status_code=404, content={"error": "No se encontró el registro a eliminar"})

        save_staff_config(staff)
        return {"status": "ok", "staff": load_staff_config()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error eliminando personal: {str(e)}"})

@app.post("/api/config/staff/update")
async def update_staff_member(request: Request):
    try:
        data = await request.json()
        role = str(data.get("role", "")).strip().lower()
        old_name = str(data.get("old_name", "")).strip()
        new_name = str(data.get("new_name", "")).strip()

        if role not in ["supervisor", "operador"]:
            return JSONResponse(status_code=400, content={"error": "role debe ser 'supervisor' u 'operador'"})
        if not old_name or not new_name:
            return JSONResponse(status_code=400, content={"error": "old_name y new_name son requeridos"})

        staff = load_staff_config()
        key = "supervisores" if role == "supervisor" else "operadores"
        values = staff.get(key, [])

        if any(str(v).strip().lower() == new_name.lower() for v in values):
            return JSONResponse(status_code=400, content={"error": f"{role} ya existe"})

        replaced = False
        updated = []
        for v in values:
            if str(v).strip().lower() == old_name.lower() and not replaced:
                updated.append(new_name)
                replaced = True
            else:
                updated.append(v)

        if not replaced:
            return JSONResponse(status_code=404, content={"error": "No se encontró el registro a modificar"})

        staff[key] = updated
        save_staff_config(staff)
        return {"status": "ok", "staff": load_staff_config()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error modificando personal: {str(e)}"})

@app.get("/api/config/shift-presets")
def get_shift_presets():
    return load_shift_presets()

@app.post("/api/config/shift-presets")
async def upsert_shift_preset(request: Request):
    data = await request.json()
    nombre = str(data.get("nombre", "")).strip()
    inicio = str(data.get("inicio", "")).strip()
    termino = str(data.get("termino", "")).strip()
    colacion = str(data.get("colacion", "")).strip()

    if not nombre:
        return JSONResponse(status_code=400, content={"error": "nombre es requerido"})

    if parse_hhmm_or_none(inicio) is None or parse_hhmm_or_none(termino) is None or parse_hhmm_or_none(colacion) is None:
        return JSONResponse(status_code=400, content={"error": "inicio, termino y colacion deben tener formato HH:MM"})

    try:
        line_fill_green_percent = float(data.get("line_fill_green_percent", 95))
        line_fill_amber_percent = float(data.get("line_fill_amber_percent", 80))
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"error": "Umbrales de llenado deben ser numéricos"})
    if line_fill_green_percent <= 0 or line_fill_green_percent > 200:
        return JSONResponse(status_code=400, content={"error": "Umbral verde debe estar entre 0 y 200"})
    if line_fill_amber_percent < 0 or line_fill_amber_percent >= line_fill_green_percent:
        return JSONResponse(status_code=400, content={"error": "Umbral ámbar debe ser >= 0 y menor al verde"})

    presets = load_shift_presets()
    presets[nombre] = {
        "inicio": inicio,
        "termino": termino,
        "colacion": colacion,
        "line_fill_green_percent": line_fill_green_percent,
        "line_fill_amber_percent": line_fill_amber_percent,
    }
    save_shift_presets(presets)
    return {"status": "ok", "presets": load_shift_presets()}

@app.get("/api/config/kpi-model")
def get_kpi_model_config():
    return load_kpi_model()

@app.get("/api/config/kpi-model/template")
def get_kpi_model_template():
    return default_kpi_model()

@app.post("/api/config/kpi-model")
async def save_kpi_model_config(request: Request):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"error": "JSON inválido para modelo KPI"})
        save_kpi_model(payload)
        return {"status": "ok", "model": load_kpi_model()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando modelo KPI: {str(e)}"})

@app.post("/api/config/kpi-model/upload")
async def upload_kpi_model_config(file: UploadFile = File(...)):
    try:
        content = await file.read()
        text = content.decode("utf-8-sig")
        payload = json.loads(text)
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"error": "Formato de archivo no válido"})
        save_kpi_model(payload)
        return {"status": "ok", "model": load_kpi_model()}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": f"No fue posible cargar el archivo: {str(e)}"})

@app.get("/api/config/consumo-programa")
def get_consumo_program_config():
    program = load_consumo_program()
    potential_table = load_escuadria_potential_table()
    validation_error = validate_consumo_program_no_overlap(program)
    rows = [_calc_consumo_item_with_potential(i, potential_table) for i in (program.get("items") or [])]
    active = get_active_consumo_program(datetime.now(), potential_table)
    return {
        "status": "ok",
        "program": {
            "version": program.get("version", 1),
            "machine_shares": {"cepilladora": 70, "sorter": 30},
            "items": rows,
        },
        "active": active,
        "validation_error": validation_error,
        "lugloader_source_found": bool(potential_table.get("source_found")),
        "lugloader_source_file": potential_table.get("source_file"),
        "lugloader_warning": potential_table.get("warning"),
    }

@app.get("/api/indicadores/shift-history/latest")
def get_latest_indicadores_shift_history(shift_signature: str = ""):
    signature = str(shift_signature or "").strip()
    if not signature:
        return JSONResponse(status_code=400, content={"error": "shift_signature es requerido"})

    init_indicadores_history_db()
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """
            SELECT id, shift_signature, shift_date, shift_name, shift_start, shift_end,
                   colacion, supervisor, operador, total_programs, total_rows,
                   total_pieces, archived_at, source, payload_json
            FROM indicadores_shift_history
            WHERE shift_signature = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (signature,)
        ).fetchone()
        if row is None:
            return JSONResponse(status_code=404, content={"error": "No hay historial para esa firma de turno"})

        payload_json = str(row["payload_json"] or "")
        payload = None
        try:
            payload = json.loads(payload_json) if payload_json else None
        except Exception:
            payload = None

        return {
            "status": "ok",
            "item": dict(row),
            "payload": payload,
        }
    finally:
        conn.close()

@app.post("/api/config/consumo-programa")
async def save_consumo_program_config(request: Request):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"error": "Payload inválido"})

        to_save = payload.get("program") if isinstance(payload.get("program"), dict) else payload
        normalized = normalize_consumo_program(to_save)
        overlap_error = validate_consumo_program_no_overlap(normalized)
        if overlap_error:
            return JSONResponse(status_code=400, content={"error": overlap_error})

        saved = save_consumo_program(normalized)
        return {"status": "ok", "program": saved}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando programación de consumo: {str(e)}"})

@app.get("/api/config/consumo-programa/active")
def get_consumo_program_active():
    potential_table = load_escuadria_potential_table()
    active = get_active_consumo_program(datetime.now(), potential_table)
    return {
        "status": "ok",
        "active": active,
        "lugloader_source_found": bool(potential_table.get("source_found")),
        "lugloader_source_file": potential_table.get("source_file"),
        "lugloader_warning": potential_table.get("warning"),
    }

@app.get("/api/config/consumo-programa/preview")
def preview_consumo_program(escuadria_cepilladora: str, escuadria_sorter: str):
    esc_cep = normalize_key_text(escuadria_cepilladora)
    esc_sort = normalize_key_text(escuadria_sorter)
    if not esc_cep or not esc_sort:
        return JSONResponse(status_code=400, content={"error": "escuadria_cepilladora y escuadria_sorter son requeridas"})

    potential_table = load_escuadria_potential_table()
    item = {
        "id": "preview",
        "nombre": "Preview",
        "inicio": "00:00",
        "termino": "00:01",
        "escuadria_cepilladora": esc_cep,
        "escuadria_sorter": esc_sort,
        "activo": True,
    }
    return {
        "status": "ok",
        "preview": _calc_consumo_item_with_potential(item, potential_table),
        "lugloader_source_found": bool(potential_table.get("source_found")),
        "lugloader_source_file": potential_table.get("source_file"),
        "lugloader_warning": potential_table.get("warning"),
    }

def _parse_escuadria_filter(escuadria_filter: str, tolerance_mm: float) -> list:
    """
    Parsea "TxW" o "T1xW1,T2xW2" (para MIX) y retorna una lista de condiciones $or
    para filtrar piezas por dimensiones del sensor dentro de la tolerancia.
    Retorna [] si el formato es inválido (no aplica filtro).
    Usa: sensors.thickness_sensor.value y sensors.width_sensor.value como primarios;
    fallback a product.thickness_nominal / product.width_nominal.
    """
    if not escuadria_filter:
        return []
    dims_conditions = []
    for pair in str(escuadria_filter).strip().split(","):
        parts = [p.strip() for p in pair.lower().split("x") if p.strip()]
        if len(parts) != 2:
            continue
        try:
            t_mm = float(parts[0])
            w_mm = float(parts[1])
        except ValueError:
            continue
        if t_mm <= 0 or w_mm <= 0:
            continue
        tol = max(1.0, safe_float(tolerance_mm))
        # Condición: dimensiones dentro de tolerancia en sensor O nominal del producto
        dims_conditions.append({
            "$and": [
                {"$or": [
                    {"sensors.thickness_sensor.value": {"$gte": t_mm - tol, "$lte": t_mm + tol}},
                    {"product.thickness_nominal": {"$gte": t_mm - tol, "$lte": t_mm + tol}},
                ]},
                {"$or": [
                    {"sensors.width_sensor.value": {"$gte": w_mm - tol, "$lte": w_mm + tol}},
                    {"product.width_nominal": {"$gte": w_mm - tol, "$lte": w_mm + tol}},
                ]},
            ]
        })
    return dims_conditions


def _build_dead_time_exclusion_filter(start_dt: datetime, end_dt: datetime) -> list:
    """
    Consulta dead_times en el rango y devuelve una lista de condiciones $nor-compatible
    para excluir piezas cuyo created_at cae dentro de cualquier ventana de paro registrada.
    Retorna [] si no hay eventos o si db no está disponible.
    """
    if db is None:
        return []
    try:
        # Buscamos paros que se solapan con el rango: un evento con timestamp T y duración D
        # cubre [T, T+D]. Incluimos eventos cuyo inicio o fin queda dentro del rango.
        cursor = db.dead_times.find(
            {"timestamp": {"$gte": start_dt - timedelta(minutes=30), "$lte": end_dt}},
            {"_id": 0, "timestamp": 1, "duration": 1},
        )
        filters = []
        for event in cursor:
            ts = event.get("timestamp")
            duration_sec = safe_float(event.get("duration") or 0)
            if not isinstance(ts, datetime) or duration_sec <= 0:
                continue
            dead_end = ts + timedelta(seconds=duration_sec)
            # Solo agregar si la ventana se solapa efectivamente con el rango consultado
            if dead_end < start_dt or ts > end_dt:
                continue
            # Clamp al rango para no excluir más de lo necesario
            window_start = max(ts, start_dt)
            window_end = min(dead_end, end_dt)
            filters.append({"created_at": {"$gte": window_start, "$lte": window_end}})
        return filters
    except Exception:
        return []


@app.post("/api/pieces/count-batch")
async def count_pieces_batch(request: Request):
    """
    Cuenta piezas para múltiples programas usando count_documents (mismo camino que count-period).
    Body: [{programId, start_iso, end_iso, escuadria_filter?}]
    Retorna: {results: [{programId, pieces_count, ppm_real}]}
    """
    try:
        items = await request.json()
        if not isinstance(items, list) or not items:
            return JSONResponse(status_code=400, content={"error": "Se esperaba array de items"})

        if db is None:
            # Modo degradado: mantener contrato del endpoint para que frontend no rompa refresco.
            degraded_results = []
            for item in items:
                pid = str(item.get("programId", ""))
                start_dt = parse_iso_or_none(str(item.get("start_iso", "") or ""))
                end_dt = parse_iso_or_none(str(item.get("end_iso", "") or ""))
                if not pid or not start_dt or not end_dt or end_dt <= start_dt:
                    continue
                degraded_results.append({
                    "programId": pid,
                    "pieces_count": 0,
                    "ppm_real": 0.0,
                    "clamped_to_last_active": bool(item.get("clamp_to_last_active")),
                    "exclude_dead_times": bool(item.get("exclude_dead_times")),
                    "include_stop": bool(item.get("include_stop")),
                    "include_reject": bool(item.get("include_reject")),
                    "source": "offline_no_db",
                })
            return {
                "status": "ok",
                "degraded_mode": True,
                "reason": "db_unavailable",
                "results": degraded_results,
            }

        fo_cfg = load_fo_restricciones_config()
        dim_tolerance_mm = safe_float(fo_cfg.get("escuadria_dim_tolerance_mm") or 8.0)

        results = []
        for item in items:
            pid = str(item.get("programId", ""))
            start_dt = parse_iso_or_none(str(item.get("start_iso", "") or ""))
            end_dt   = parse_iso_or_none(str(item.get("end_iso", "")   or ""))
            if not pid or not start_dt or not end_dt or end_dt <= start_dt:
                continue

            clamp_to_last_active = str(item.get("clamp_to_last_active", "")).strip().lower() in {"1", "true", "yes", "on"}
            exclude_dead_times = str(item.get("exclude_dead_times", "")).strip().lower() in {"1", "true", "yes", "on"}
            include_stop = str(item.get("include_stop", "")).strip().lower() in {"1", "true", "yes", "on"}
            include_reject = str(item.get("include_reject", "")).strip().lower() in {"1", "true", "yes", "on"}
            effective_end_dt = end_dt
            if clamp_to_last_active:
                last_active_doc = db.datalogger_products.find_one(
                    {
                        "created_at": {
                            "$gte": start_dt,
                            "$lte": end_dt,
                        },
                        "stop": {"$ne": True},
                    },
                    {"_id": 0, "created_at": 1},
                    sort=[("created_at", -1)],
                )
                last_active_at = (last_active_doc or {}).get("created_at")
                if isinstance(last_active_at, datetime):
                    normalized_last_active_at = last_active_at
                    if normalized_last_active_at.tzinfo is None and end_dt.tzinfo is not None:
                        normalized_last_active_at = normalized_last_active_at.replace(tzinfo=timezone.utc)
                    elif normalized_last_active_at.tzinfo is not None and end_dt.tzinfo is None:
                        normalized_last_active_at = normalized_last_active_at.replace(tzinfo=None)
                    effective_end_dt = min(end_dt, normalized_last_active_at)
                else:
                    effective_end_dt = start_dt

            esc_filter = str(item.get("escuadria_filter") or "").strip()
            esc_conditions = _parse_escuadria_filter(esc_filter, dim_tolerance_mm)
            dead_time_filters = _build_dead_time_exclusion_filter(start_dt, effective_end_dt) if exclude_dead_times else []

            query: dict = {
                "created_at": {"$gte": start_dt, "$lte": effective_end_dt},
            }
            if not include_stop:
                query["stop"] = {"$ne": True}
            if not include_reject:
                query["reject"] = {"$ne": True}
            if dead_time_filters:
                query["$nor"] = dead_time_filters
            if esc_conditions:
                if len(esc_conditions) == 1:
                    query["$and"] = esc_conditions[0]["$and"]
                else:
                    query["$or"] = esc_conditions

            count = db.datalogger_products.count_documents(query)
            minutes_elapsed = (effective_end_dt - start_dt).total_seconds() / 60.0
            ppm = count / minutes_elapsed if minutes_elapsed > 0 else 0.0
            results.append({
                "programId": pid,
                "pieces_count": count,
                "ppm_real": round(ppm, 2),
                "clamped_to_last_active": bool(clamp_to_last_active),
                "exclude_dead_times": bool(exclude_dead_times),
                "include_stop": bool(include_stop),
                "include_reject": bool(include_reject),
            })

        return {"results": results}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"count-batch error: {str(e)}"})


@app.get("/api/pieces/count-period")
def get_pieces_count_period(start_iso: str, end_iso: str, clamp_to_last_active: bool = False, exclude_dead_times: bool = True, escuadria_filter: str = "", include_stop: bool = False, include_reject: bool = False):
    """
    Get real piece count from TISA database for a time period.
    start_iso and end_iso should be ISO format datetime strings.
    exclude_dead_times=True (por defecto): excluye piezas cuyo timestamp cae dentro
    de una ventana de paro registrada en dead_times (belt drain durante TM).
    escuadria_filter: "TxW" o "T1xW1,T2xW2" para MIX. Filtra piezas por dimensiones
    del sensor/nominal del producto, excluyendo belt drain de escuadrías diferentes.
    """
    try:
        start_dt = parse_iso_or_none(start_iso)
        end_dt = parse_iso_or_none(end_iso)
        
        if not start_dt or not end_dt:
            return JSONResponse(
                status_code=400,
                content={"error": "start_iso y end_iso deben ser timestamps ISO válidos"}
            )
        
        if db is None:
            minutes_elapsed = max(0.0, (end_dt - start_dt).total_seconds() / 60.0)
            return {
                "status": "ok",
                "start": start_iso,
                "end": end_iso,
                "effective_end": end_iso,
                "last_active_at": None,
                "clamped_to_last_active": bool(clamp_to_last_active),
                "exclude_dead_times": bool(exclude_dead_times),
                "include_stop": bool(include_stop),
                "include_reject": bool(include_reject),
                "dead_time_windows_applied": 0,
                "escuadria_filter_applied": bool(str(escuadria_filter or "").strip()),
                "escuadria_filter": escuadria_filter or None,
                "pieces_count": 0,
                "rejected_count": 0,
                "stopped_count": 0,
                "evacuated_count": 0,
                "minutes_elapsed": round(minutes_elapsed, 2),
                "ppm_real": 0.0,
                "reject_percent": 0.0,
                "degraded_mode": True,
                "source": "offline_no_db",
            }
        
        effective_end_dt = end_dt
        last_active_at = None
        if clamp_to_last_active:
            last_active_doc = db.datalogger_products.find_one(
                {
                    "created_at": {
                        "$gte": start_dt,
                        "$lte": end_dt,
                    },
                    "stop": {"$ne": True},
                },
                {"_id": 0, "created_at": 1},
                sort=[("created_at", -1)],
            )
            if last_active_doc:
                last_active_at = last_active_doc.get("created_at")
                if isinstance(last_active_at, datetime):
                    normalized_last_active_at = last_active_at
                    if normalized_last_active_at.tzinfo is None and end_dt.tzinfo is not None:
                        normalized_last_active_at = normalized_last_active_at.replace(tzinfo=timezone.utc)
                    elif normalized_last_active_at.tzinfo is not None and end_dt.tzinfo is None:
                        normalized_last_active_at = normalized_last_active_at.replace(tzinfo=None)
                    effective_end_dt = min(end_dt, normalized_last_active_at)
                    last_active_at = normalized_last_active_at
            else:
                effective_end_dt = start_dt

        # Ventanas de paro registradas en dead_times → excluir piezas de belt drain
        dead_time_nor_filters = _build_dead_time_exclusion_filter(start_dt, effective_end_dt) if exclude_dead_times else []
        dead_time_windows_applied = len(dead_time_nor_filters)

        # Filtro por dimensiones de escuadría: excluye piezas de otra escuadría (belt drain cambio de programa)
        fo_cfg = load_fo_restricciones_config()
        dim_tolerance_mm = safe_float(fo_cfg.get("escuadria_dim_tolerance_mm") or 8.0)
        escuadria_dim_conditions = _parse_escuadria_filter(escuadria_filter, dim_tolerance_mm)
        escuadria_filter_applied = bool(escuadria_dim_conditions)

        # Query TISA datalogger_products
        # Solo se cuentan piezas que pasaron efectivamente por la linea:
        # se excluyen stop=True (detenidas/buzones de paro) y reject=True (rechazos).
        # Criterio consistente con accepted_total en /api/stats/today.
        query = {
            "created_at": {
                "$gte": start_dt,
                "$lte": effective_end_dt
            },
        }
        if not include_stop:
            query["stop"] = {"$ne": True}
        if not include_reject:
            query["reject"] = {"$ne": True}
        if dead_time_nor_filters:
            query["$nor"] = dead_time_nor_filters
        if escuadria_dim_conditions:
            # Si hay varias escuadrías (MIX) la pieza debe cumplir al menos una
            if len(escuadria_dim_conditions) == 1:
                query["$and"] = escuadria_dim_conditions[0]["$and"]
            else:
                query["$or"] = escuadria_dim_conditions
        
        count = db.datalogger_products.count_documents(query)
        
        # Stats adicionales sobre el universo completo (sin filtro de stop/reject).
        query_all = {
            "created_at": {
                "$gte": start_dt,
                "$lte": effective_end_dt
            }
        }
        rejected = db.datalogger_products.count_documents({**query_all, "reject": True})
        stopped = db.datalogger_products.count_documents({**query_all, "stop": True})
        evacuated = db.datalogger_products.count_documents({**query_all, "evacuate": True})
        
        minutes_elapsed = (effective_end_dt - start_dt).total_seconds() / 60.0
        ppm_real = count / minutes_elapsed if minutes_elapsed > 0 else 0.0
        
        return {
            "status": "ok",
            "start": start_iso,
            "end": end_iso,
            "effective_end": effective_end_dt.isoformat() if isinstance(effective_end_dt, datetime) else end_iso,
            "last_active_at": last_active_at.isoformat() if isinstance(last_active_at, datetime) else None,
            "clamped_to_last_active": bool(clamp_to_last_active),
            "exclude_dead_times": bool(exclude_dead_times),
            "include_stop": bool(include_stop),
            "include_reject": bool(include_reject),
            "dead_time_windows_applied": dead_time_windows_applied,
            "escuadria_filter_applied": escuadria_filter_applied,
            "escuadria_filter": escuadria_filter or None,
            "pieces_count": count,
            "rejected_count": rejected,
            "stopped_count": stopped,
            "evacuated_count": evacuated,
            "minutes_elapsed": round(minutes_elapsed, 2),
            "ppm_real": round(ppm_real, 2),
            "reject_percent": round(100 * rejected / count, 2) if count > 0 else 0.0,
        }
    
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Error consultando piezas: {str(e)}"}
        )


def _build_local_ranges_for_program_day(base_day: datetime, inicio: str, termino: str):
    start_min = hhmm_to_minutes(inicio)
    end_min = hhmm_to_minutes(termino)
    if start_min is None or end_min is None:
        return []

    day_start = datetime(base_day.year, base_day.month, base_day.day)
    if end_min > start_min:
        return [(
            day_start + timedelta(minutes=start_min),
            day_start + timedelta(minutes=end_min),
        )]

    # Tramo cruzando medianoche: [inicio..24:00) + [00:00..termino)
    if end_min < start_min:
        return [
            (
                day_start + timedelta(minutes=start_min),
                day_start + timedelta(days=1),
            ),
            (
                day_start,
                day_start + timedelta(minutes=end_min),
            ),
        ]

    # Inicio y término iguales no aportan minutos efectivos.
    return []


def _is_hhmm_in_range(hhmm_value: str, inicio: str, termino: str) -> bool:
    v = hhmm_to_minutes(hhmm_value)
    s = hhmm_to_minutes(inicio)
    e = hhmm_to_minutes(termino)
    if v is None or s is None or e is None:
        return False
    if e > s:
        return s <= v < e
    if e < s:
        return v >= s or v < e
    return False


def _compute_consumo_program_kpis_for_day(day_local: datetime, potential_table: dict = None, now_local: datetime = None):
    table = potential_table or load_escuadria_potential_table()
    program = load_consumo_program()
    items = [i for i in (program.get("items") or []) if i.get("activo", True)]
    # now_local: hora de corte para programas en curso. Si es None se usa now().
    # Para el historial (fecha pasada) se pasa explicitamente el fin del turno.
    _now_local = now_local or datetime.now()

    rows = []
    total_minutes = 0.0
    total_pieces_run = 0
    total_pieces = 0
    total_rejects = 0
    weighted_target_sum = 0.0
    weighted_real_sum = 0.0

    for item in items:
        item_calc = _calc_consumo_item_with_potential(item, table)
        target_ppm = max(0.0, safe_float(item_calc.get("potencial_mix_lpm")))
        local_ranges = _build_local_ranges_for_program_day(day_local, item.get("inicio"), item.get("termino"))

        pieces_total = 0
        rejects = 0
        run_pieces = 0
        minutes = 0.0

        for local_start, local_end in local_ranges:
            if local_end <= local_start:
                continue

            # Acotar local_end al instante actual para programas en curso.
            # Programas ya terminados no se ven afectados (local_end <= _now_local).
            # Programas futuros (local_start > _now_local) quedan con 0 minutos y se saltean.
            effective_end = min(local_end, _now_local)
            if effective_end <= local_start:
                continue

            minutes += max(0.0, (effective_end - local_start).total_seconds() / 60.0)

            utc_start = local_start + timedelta(hours=UTC_OFFSET_HOURS)
            utc_end = effective_end + timedelta(hours=UTC_OFFSET_HOURS)

            cursor = db.datalogger_products.find(
                {"created_at": {"$gte": utc_start, "$lt": utc_end}},
                {"_id": 0, "reject": 1, "stop": 1},
            )

            for doc in cursor:
                pieces_total += 1
                if doc.get("reject") is True:
                    rejects += 1
                if doc.get("stop") is not True:
                    run_pieces += 1

        ppm_real = (run_pieces / minutes) if minutes > 0 else 0.0
        cumplimiento = ((ppm_real / target_ppm) * 100.0) if target_ppm > 0 else 0.0
        expected_pieces = target_ppm * minutes

        rows.append({
            "id": item_calc.get("id"),
            "nombre": item_calc.get("nombre"),
            "inicio": item_calc.get("inicio"),
            "termino": item_calc.get("termino"),
            "escuadria_cepilladora": item_calc.get("escuadria_cepilladora"),
            "escuadria_sorter": item_calc.get("escuadria_sorter"),
            "minutes": round(minutes, 2),
            "target_ppm": round_lpm(target_ppm),
            "real_ppm": round_lpm(ppm_real),
            "expected_pieces": int(round(expected_pieces)),
            "pieces_total": int(pieces_total),
            "pieces_run": int(run_pieces),
            "rejects": int(rejects),
            "reject_percent": round((rejects / pieces_total * 100.0), 2) if pieces_total > 0 else 0.0,
            "cumplimiento_percent": round(cumplimiento, 2),
        })

        total_minutes += minutes
        total_pieces += pieces_total
        total_pieces_run += run_pieces
        total_rejects += rejects
        weighted_target_sum += target_ppm * minutes
        weighted_real_sum += ppm_real * minutes

    global_target_ppm = (weighted_target_sum / total_minutes) if total_minutes > 0 else 0.0
    global_real_ppm = (weighted_real_sum / total_minutes) if total_minutes > 0 else 0.0
    global_cumpl = ((global_real_ppm / global_target_ppm) * 100.0) if global_target_ppm > 0 else 0.0

    return {
        "fecha": day_local.strftime("%Y-%m-%d"),
        "rows": rows,
        "global": {
            "minutes": round(total_minutes, 2),
            "target_ppm": round_lpm(global_target_ppm),
            "real_ppm": round_lpm(global_real_ppm),
            "cumplimiento_percent": round(global_cumpl, 2),
            "pieces_total": int(total_pieces),
            "pieces_run": int(total_pieces_run),
            "rejects": int(total_rejects),
            "reject_percent": round((total_rejects / total_pieces * 100.0), 2) if total_pieces > 0 else 0.0,
        },
        "validation_error": validate_consumo_program_no_overlap(program),
        "lugloader_warning": table.get("warning"),
    }


@app.get("/api/config/consumo-programa/kpis")
def get_consumo_program_kpis(fecha: str = None):
    try:
        if db is None:
            return JSONResponse(status_code=503, content={"error": "Database unavailable"})

        if fecha:
            try:
                day_local = datetime.strptime(fecha, "%Y-%m-%d")
            except Exception:
                return JSONResponse(status_code=400, content={"error": "fecha debe tener formato YYYY-MM-DD"})
            # Para fecha histórica, usar fin del día para capturar todo el día completo.
            hist_now_local = day_local + timedelta(days=1)
        else:
            now_local = datetime.now()
            day_local = datetime(now_local.year, now_local.month, now_local.day)
            hist_now_local = now_local

        kpis = _compute_consumo_program_kpis_for_day(day_local, now_local=hist_now_local)
        return {
            "status": "ok",
            **kpis,
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error calculando KPI por programa: {str(e)}"})

@app.get("/api/stats/today")
def get_today_stats():
    """Returns the total pieces and rejects for the current shift."""
    try:
        if db is None:
            if DEMO_MODE:
                return get_offline_sim_snapshot().get("stats")
            return {"error": "Database unavailable"}

        now = datetime.now()
        shift_info = get_shift_info(now)
        shift_start = shift_info["start"]
        shift_end = shift_info["end"]
        calc_end = min(now, shift_end)

        shift_key = (
            str(shift_info.get("name")),
            shift_start.isoformat() if isinstance(shift_start, datetime) else str(shift_start),
            shift_end.isoformat() if isinstance(shift_end, datetime) else str(shift_end),
        )
        now_ts = time.time()
        with today_stats_cache_lock:
            if (
                today_stats_cache.get("payload") is not None
                and today_stats_cache.get("shift_key") == shift_key
                and (now_ts - float(today_stats_cache.get("ts") or 0.0)) < TODAY_STATS_CACHE_TTL_SECONDS
            ):
                return today_stats_cache.get("payload")
        
        # Ajuste UTC (+3h) asumiendo que Tisa Mongo está en UTC y Local está en UTC-3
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

        cursor = db.datalogger_products.find(
            {"created_at": {"$gte": utc_start, "$lte": utc_end}},
            {"_id": 0, "created_at": 1, "bin_id": 1, "reject": 1, "stop": 1, "product.width_nominal": 1, "product.thickness_nominal": 1, "product.width": 1, "product.thickness": 1, "product.name": 1, "product.product_name": 1, "product.description": 1, "measured_length": 1, "length.nominal": 1, "length.value": 1, "sensors.edge_near_sensor.value": 1, "sensors.edge_far_sensor.value": 1, "sensors.edge_sensor.value": 1}
        ).sort("created_at", 1)
        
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
                
            # Entradas/Salidas logic para calcular 'Perdida por despunte o corte' igual que Tisa
            # Se usa la misma seccion transversal nominal para ambos, la perdida entra puramente por el delta de largo
            s = doc.get("sensors") or {}
            p = doc.get("product") or {}
            
            w_nom = safe_float(p.get("width_nominal") or p.get("width") or s.get("width_sensor", {}).get("value"))
            t_nom = safe_float(p.get("thickness_nominal") or p.get("thickness") or s.get("thickness_sensor", {}).get("value"))
            
            # Largo de entrada es el real medido por el escáner
            l_in = safe_float(doc.get("measured_length") or s.get("length_sensor", {}).get("value"))
            
            # Largo final es el bloque "length" (nominal al cual se la asignó la pieza)
            len_obj = doc.get("length") or {}
            l_out = safe_float(len_obj.get("nominal") or len_obj.get("value") or l_in)

            created_at = doc.get("created_at")
            if doc.get("stop") is not True and isinstance(created_at, datetime):
                piece_samples.append(created_at)
                if l_in > 0:
                    piece_length_samples.append((created_at, l_in))
            
            long_entrada += l_in
            long_salida += l_out
            
            vol_entrada += (w_nom * t_nom * l_in) / 1000000000.0
            vol_salida += (w_nom * t_nom * l_out) / 1000000000.0

            # Mezcla de escuadrías para potencial dinámico (solo piezas no rechazo)
            if not is_reject:
                prod_name = p.get("name") or p.get("product_name") or p.get("description")
                esc_key = extract_escuadria_from_name(prod_name)
                if not esc_key:
                    esc_key = normalize_escuadria_key(t_nom, w_nom)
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
                    piece_spec = _safe_piece_dims_for_restriction(doc)
                    if piece_spec is not None:
                        accepted_piece_specs.append(piece_spec)

        potential_table = load_escuadria_potential_table()
        fo_restricciones_cfg = load_fo_restricciones_config()
        effective_minutes = float(shift_info["effective_minutes"])
        planned_effective_minutes = float(shift_info["planned_effective_minutes"])
        target_lpm_base = round_lpm(potential_table.get("base_lpm") or 140)
        weighted_sum = 0.0
        weighted_count = 0
        table_count = 0
        escuadria_mix = []

        for esc_key, cnt in sorted(escuadria_counts.items(), key=lambda x: x[1], reverse=True):
            pot_lpm, source = calc_potential_lpm_for_escuadria(esc_key, potential_table, target_lpm_base)
            weighted_sum += pot_lpm * cnt
            weighted_count += cnt
            if source == "tabla":
                table_count += cnt
            escuadria_mix.append({
                "escuadria": esc_key,
                "pieces": int(cnt),
                "potential_lpm": round_lpm(pot_lpm),
                "source": source,
            })

        target_lpm_dynamic = round_lpm((weighted_sum / weighted_count) if weighted_count > 0 else target_lpm_base)
        target_lpm = max(1.0, target_lpm_dynamic)
        potential_source = "meta_dinamica_escuadria" if weighted_count > 0 else "meta_base_turno"
        escuadria_coverage_percent = (table_count / weighted_count * 100.0) if weighted_count > 0 else 0.0

        consumo_program_active = get_active_consumo_program(now, potential_table)
        consumo_target_lpm = None
        if consumo_program_active:
            consumo_target_lpm = round_lpm(consumo_program_active.get("potencial_mix_lpm"))
            target_lpm = max(1.0, consumo_target_lpm)
            potential_source = "programa_consumo_70_30"

        day_local = datetime(now.year, now.month, now.day)
        program_kpi_payload = _compute_consumo_program_kpis_for_day(day_local, potential_table, now_local=now)
        program_rows = list(program_kpi_payload.get("rows") or [])
        now_hhmm = now.strftime("%H:%M")
        program_active_kpi = next(
            (r for r in program_rows if _is_hhmm_in_range(now_hhmm, r.get("inicio"), r.get("termino"))),
            None,
        )

        if consumo_program_active is None and program_rows:
            if program_active_kpi:
                consumo_target_lpm = round_lpm(program_active_kpi.get("target_ppm"))
                target_lpm = max(1.0, consumo_target_lpm)
                potential_source = "programa_consumo_70_30"

        # Modelo detallado: calculado para referencia pero sin override de meta.
        kpi_model = load_kpi_model()
        model_calc = calc_machine_mix_target(kpi_model, target_lpm, potential_table)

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
        # FO por escuadria: factor_i = piezas_efectivas_i / piezas_esperadas_i,
        # donde piezas_esperadas_i = potencial_i * minutos_i,
        # y minutos_i se aproxima por participacion de piezas en el turno.
        fo_escuadria_rows = []
        fo_escuadria_values = []
        fo_expected_total = 0.0
        fo_effective_total = float(accepted_total)
        if accepted_total > 0 and effective_minutes > 0:
            shift_utc_start = shift_info["start"] + timedelta(hours=UTC_OFFSET_HOURS)
            bucket_minutes = 10
            events_sorted = sorted(escuadria_events, key=lambda item: item[0])
            buckets = {}
            for ts, esc_key in events_sorted:
                if not isinstance(ts, datetime) or not esc_key:
                    continue
                rel_seconds = max(0.0, (ts - shift_utc_start).total_seconds())
                bucket_index = int(rel_seconds // (bucket_minutes * 60.0))
                b_start = shift_utc_start + timedelta(minutes=bucket_index * bucket_minutes)
                b_end = b_start + timedelta(minutes=bucket_minutes)
                b = buckets.get(b_start)
                if b is None:
                    b = {"start": b_start, "end": b_end, "counts": {}}
                    buckets[b_start] = b
                b["counts"][esc_key] = b["counts"].get(esc_key, 0) + 1

            bucket_list = [buckets[k] for k in sorted(buckets.keys())]
            segments = []
            for b in bucket_list:
                esc_counts = b["counts"]
                esc_sorted = sorted(esc_counts.items(), key=lambda x: x[1], reverse=True)
                esc_set = tuple(sorted(esc_counts.keys()))
                seg_type = "Mix" if len(esc_set) > 1 else "Unico"
                dominant = esc_sorted[0][0] if esc_sorted else None
                signature = (seg_type, esc_set if seg_type == "Mix" else dominant)

                if not segments or segments[-1]["signature"] != signature:
                    segments.append({
                        "signature": signature,
                        "tipo": seg_type,
                        "start": b["start"],
                        "end": b["end"],
                        "counts": dict(esc_counts),
                    })
                else:
                    segments[-1]["end"] = b["end"]
                    for k, v in esc_counts.items():
                        segments[-1]["counts"][k] = segments[-1]["counts"].get(k, 0) + v

            for idx, seg in enumerate(segments):
                start_raw_utc = seg["start"]
                end_raw_utc = segments[idx + 1]["start"] if idx + 1 < len(segments) else utc_end
                start_for_display_utc = start_raw_utc
                shortage_extra_start = 0.0
                if idx == 0 and start_raw_utc > shift_utc_start:
                    shortage_extra_start = (start_raw_utc - shift_utc_start).total_seconds() / 60.0
                    start_for_display_utc = shift_utc_start

                minutes_for_segment = max(0.0, (end_raw_utc - start_for_display_utc).total_seconds() / 60.0)
                if minutes_for_segment <= 0:
                    continue

                seg_counts = seg["counts"]
                seg_total_pieces = int(sum(seg_counts.values()))
                if seg_total_pieces <= 0:
                    continue

                esc_parts = sorted(seg_counts.items(), key=lambda x: x[1], reverse=True)
                if seg["tipo"] == "Mix":
                    esc_label = "-".join([k for k, _ in esc_parts])
                else:
                    esc_label = esc_parts[0][0]

                weighted_potential = 0.0
                sources = []
                for esc_key, piece_cnt in esc_parts:
                    pot_lpm, src = calc_potential_lpm_for_escuadria(esc_key, potential_table, target_lpm_base)
                    weighted_potential += pot_lpm * piece_cnt
                    sources.append(src)
                potential_lpm = round_lpm(weighted_potential / max(1, seg_total_pieces))

                minute_share = minutes_for_segment / max(1e-9, effective_minutes)
                detencion_minutes = max(0.0, dead_time_stats["total_minutes"] * minute_share)
                shortage_minutes = max(0.0, empty_line_stats["wood_shortage_minutes"] * minute_share) + shortage_extra_start
                net_minutes = max(0.0, minutes_for_segment - detencion_minutes - shortage_minutes)
                expected_pieces = potential_lpm * minutes_for_segment
                fo_expected_total += expected_pieces

                lost_pieces = shortage_minutes * potential_lpm
                llenado_percent = (seg_total_pieces / (seg_total_pieces + lost_pieces) * 100.0) if (seg_total_pieces + lost_pieces) > 0 else 0.0
                uso_percent = (net_minutes / minutes_for_segment * 100.0) if minutes_for_segment > 0 else 0.0
                ritmo_row_ppm = (seg_total_pieces / net_minutes) if net_minutes > 0 else 0.0
                ritmo_row_percent = (ritmo_row_ppm / potential_lpm * 100.0) if potential_lpm > 0 else 0.0
                factor_percent = (seg_total_pieces / expected_pieces * 100.0) if expected_pieces > 0 else 0.0
                fo_escuadria_values.append(factor_percent)

                inicio_local = (start_for_display_utc - timedelta(hours=UTC_OFFSET_HOURS)).strftime("%H:%M") if isinstance(start_for_display_utc, datetime) else None
                fin_local = (end_raw_utc - timedelta(hours=UTC_OFFSET_HOURS)).strftime("%H:%M") if isinstance(end_raw_utc, datetime) else None

                fo_escuadria_rows.append({
                    "tipo": seg["tipo"],
                    "escuadria": esc_label,
                    "inicio": inicio_local,
                    "fin": fin_local,
                    "minutes_assigned": round(minutes_for_segment, 2),
                    "minutes": round(minutes_for_segment, 2),
                    "detencion_minutes": round(detencion_minutes, 2),
                    "wood_shortage_minutes": round(shortage_minutes, 2),
                    "pieces_effective": seg_total_pieces,
                    "pieces_expected": round(expected_pieces, 2),
                    "llenado_percent": round(llenado_percent, 2),
                    "uso_percent": round(uso_percent, 2),
                    "ritmo_percent": round(ritmo_row_percent, 2),
                    "factor_percent": round(factor_percent, 3),
                    "potential_lpm": potential_lpm,
                    "source": "tabla" if any(src == "tabla" for src in sources) else "formula",
                })

        fo_waiting_program = not bool(program_rows)
        if program_rows:
            fo_escuadria_rows = []
            total_program_minutes = sum(max(0.0, safe_float(r.get("minutes"))) for r in program_rows)
            total_program_minutes = max(1e-9, total_program_minutes)
            for row in program_rows:
                row_minutes = max(0.0, safe_float(row.get("minutes")))
                minute_share = row_minutes / total_program_minutes
                detencion_minutes = max(0.0, safe_float(dead_time_stats.get("total_minutes")) * minute_share)
                shortage_minutes = max(0.0, safe_float(empty_line_stats.get("wood_shortage_minutes")) * minute_share)
                net_minutes = max(0.0, row_minutes - detencion_minutes - shortage_minutes)

                potential_lpm = max(0.0, safe_float(row.get("target_ppm")))
                pieces_effective = max(0.0, safe_float(row.get("pieces_run")))
                pieces_expected = max(0.0, safe_float(row.get("expected_pieces")))
                lost_pieces = max(0.0, shortage_minutes * potential_lpm)

                llenado_percent = (pieces_effective / (pieces_effective + lost_pieces) * 100.0) if (pieces_effective + lost_pieces) > 0 else 0.0
                uso_percent = (net_minutes / row_minutes * 100.0) if row_minutes > 0 else 0.0
                ritmo_row_ppm = (pieces_effective / net_minutes) if net_minutes > 0 else 0.0
                ritmo_percent = (ritmo_row_ppm / potential_lpm * 100.0) if potential_lpm > 0 else 0.0

                fo_escuadria_rows.append({
                    "tipo": "Programa",
                    "escuadria": f"{row.get('escuadria_cepilladora')}/{row.get('escuadria_sorter')}",
                    "inicio": row.get("inicio"),
                    "fin": row.get("termino"),
                    "minutes": round(row_minutes, 2),
                    "potential_lpm": round_lpm(potential_lpm) if potential_lpm > 0 else 0.0,
                    "detencion_minutes": round(detencion_minutes, 2),
                    "wood_shortage_minutes": round(shortage_minutes, 2),
                    "pieces_effective": int(round(pieces_effective)),
                    "pieces_expected": int(round(pieces_expected)),
                    "llenado_percent": round(llenado_percent, 2),
                    "uso_percent": round(uso_percent, 2),
                    "ritmo_percent": round(ritmo_percent, 2),
                    "factor_percent": row.get("cumplimiento_percent", 0.0),
                })

            fo_percent = safe_float((program_kpi_payload.get("global") or {}).get("cumplimiento_percent"))
            fo_effective_total = safe_float((program_kpi_payload.get("global") or {}).get("pieces_run"))
            fo_expected_total = sum(safe_float(r.get("expected_pieces")) for r in program_rows)
        else:
            # FO queda en espera hasta que el operador ingrese programa.
            fo_escuadria_rows = []
            fo_percent = 0.0
            fo_effective_total = 0.0
            fo_expected_total = 0.0

        # Metodo principal FO estilo planilla usando solo TISA (sin SAP):
        # Restriccion por pieza = MIN(stacker_pack, clasificacion, trimmer1, trimmer2, lug_loader).
        fo_method = "tisa_multirestriccion_sin_sap"
        fo_breakdown = calc_tisa_multirestriction_fo(
            accepted_piece_specs,
            potential_table,
            turno_name=shift_info.get("name"),
            params=fo_restricciones_cfg,
        )
        fo_potential_minutes_total = safe_float(fo_breakdown.get("potential_minutes_total"))
        fo_restriction_lpm_avg = safe_float(fo_breakdown.get("restriction_lpm_avg"))

        if fo_potential_minutes_total > 0 and effective_minutes > 0:
            machine_minutes = max(0.0, effective_minutes)
            machine_minus_dead = max(0.0, machine_minutes - safe_float(dead_time_stats.get("total_minutes")))

            fo_percent = (fo_potential_minutes_total / machine_minutes * 100.0) if machine_minutes > 0 else 0.0
            usage_percent = (machine_minus_dead / machine_minutes * 100.0) if machine_minutes > 0 else 0.0
            ritmo_percent = (fo_potential_minutes_total / machine_minus_dead * 100.0) if machine_minus_dead > 0 else 0.0
            ritmo_real_ppm = (accepted_total / machine_minus_dead) if machine_minus_dead > 0 else 0.0
            alimentacion_maquinas_efectividad_percent = ritmo_percent

            fo_effective_total = int(safe_float(fo_breakdown.get("pieces_evaluated")))
            fo_expected_total = machine_minutes * max(0.0, fo_restriction_lpm_avg)
            fo_waiting_program = False

            bottleneck_counts = fo_breakdown.get("bottleneck_counts") or {}
            component_means = fo_breakdown.get("component_means") or {}
            total_eval = max(1, int(safe_float(fo_breakdown.get("pieces_evaluated"))))
            line_fill_lost_tmp = max(0.0, safe_float(empty_line_stats.get("wood_shortage_minutes"))) * max(0.0, target_lpm)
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
                    "detencion_minutes": round(safe_float(dead_time_stats.get("total_minutes")), 2),
                    "wood_shortage_minutes": round(safe_float(empty_line_stats.get("wood_shortage_minutes")), 2),
                    "pieces_effective": int(safe_float(fo_breakdown.get("pieces_evaluated"))),
                    "pieces_expected": round(fo_expected_total, 2),
                    "llenado_percent": round(line_fill_percent_tmp, 2),
                    "uso_percent": round(usage_percent, 2),
                    "ritmo_percent": round(ritmo_percent, 2),
                    "factor_percent": round(fo_percent, 3),
                    "source": fo_method,
                    "bottleneck_mix": {
                        k: round((safe_float(v) / total_eval) * 100.0, 2)
                        for k, v in bottleneck_counts.items()
                    },
                    "component_means_lpm": {
                        k: round(safe_float(v), 3)
                        for k, v in component_means.items()
                    },
                }
            ]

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

        # Velocidad de línea y llenado usando ventana móvil reciente.
        # La velocidad se expresa como lugs/piezas por minuto efectivo, no por minuto reloj.
        # Se descuentan colación y paradas registradas dentro de la ventana.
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

            # Tramo fuera del turno efectivo.
            if shift_utc_start > window_start_dt:
                periods.append((window_start_dt, min(utc_end, shift_utc_start)))
            if shift_utc_end < utc_end:
                periods.append((max(window_start_dt, shift_utc_end), utc_end))

            # Colación traslapada con la ventana.
            colacion_utc_start = shift_info.get("colacion_start") + timedelta(hours=UTC_OFFSET_HOURS)
            colacion_utc_end = shift_info.get("colacion_end") + timedelta(hours=UTC_OFFSET_HOURS)
            if colacion_utc_end > window_start_dt and colacion_utc_start < utc_end:
                periods.append((max(window_start_dt, colacion_utc_start), min(utc_end, colacion_utc_end)))

            # Paradas/fallas dentro de la ventana basadas en dead_times.
            try:
                dead_cursor = db.dead_times.find(
                    {
                        "timestamp": {
                            "$gte": window_start_dt - timedelta(minutes=15),
                            "$lte": utc_end,
                        }
                    },
                    {"_id": 0, "timestamp": 1, "duration": 1},
                ) if db is not None else []
                for event in dead_cursor:
                    event_start = event.get("timestamp")
                    duration_sec = max(0.0, safe_float(event.get("duration")))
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

        # Promedio robusto estilo FinScan: intervalos entre piezas en ventana ampliada,
        # excluyendo periodos no operativos y recortando outliers.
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
            avg_length_mm += max(0.0, safe_float(length_mm))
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

        # KPI Stacker 1: capas efectivas sobre capas objetivo en paquetes cerrados del turno.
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

            stacker1_rows = list(db.datalogger_products.aggregate(stacker1_pipeline, allowDiskUse=True))
            active_pkg_ids = {
                d.get("package_id")
                for d in db.bin_statuses.find(
                    {"bin_id": {"$gte": 1, "$lte": 30}},
                    {"package_id": 1},
                )
                if d.get("package_id")
            }

            closed_rows = [r for r in stacker1_rows if r.get("_id") not in active_pkg_ids]
            stacker1_packages_closed = len(closed_rows)

            for r in closed_rows:
                cfg_layers = safe_float(r.get("cfg_layers"))
                cfg_qty = safe_float(r.get("cfg_qty"))
                pieces = safe_float(r.get("pieces"))
                if cfg_layers <= 0 or cfg_qty <= 0:
                    continue

                layers_eff = pieces * cfg_layers / cfg_qty
                stacker1_layers_effective += layers_eff
                stacker1_layers_target += cfg_layers

                if pieces >= (0.95 * cfg_qty):
                    stacker1_packages_complete += 1
                else:
                    stacker1_packages_partial += 1

            if stacker1_layers_target > 0:
                stacker1_stacking_effectiveness_percent = (
                    stacker1_layers_effective / stacker1_layers_target * 100.0
                )
        except Exception as stacker1_exc:
            print(f"[API] stacker1 KPI warning: {stacker1_exc}")
        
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
                k: round(safe_float(v), 3)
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
            "line_target_lpm": round_lpm(target_lpm),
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
            "line_fill_green_percent": safe_float(shift_info.get("line_fill_green_percent", 95)),
            "line_fill_amber_percent": safe_float(shift_info.get("line_fill_amber_percent", 80)),
            "timestamp": now.isoformat(),
            "shift_name": shift_info["name"],
            "shift_start": shift_info["start"].isoformat(),
            "shift_end": shift_info["end"].isoformat(),
            "colacion_start": shift_info["colacion_start"].isoformat(),
            "colacion_end": shift_info["colacion_end"].isoformat(),
            "scheduled_minutes": shift_info["scheduled_minutes"],
            "planned_effective_minutes": shift_info["planned_effective_minutes"],
            "effective_minutes": shift_info["effective_minutes"],
            "target_lpm": round_lpm(target_lpm),
            "target_lpm_base": round_lpm(target_lpm_base),
            "target_lpm_dynamic": round_lpm(target_lpm_dynamic),
            "target_lpm_program": round_lpm(consumo_target_lpm) if consumo_target_lpm is not None else None,
            "target_lpm_model": round_lpm(model_calc.get("target_lpm")) if model_calc.get("valid") else None,
            "mix_lpm_model": round_lpm(model_calc.get("mix_lpm")) if model_calc.get("valid") else None,
            "lug_loader_lpm_model": round(safe_float(model_calc.get("lug_loader_lpm")), 3) if model_calc.get("valid") else None,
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
        with today_stats_cache_lock:
            today_stats_cache["ts"] = time.time()
            today_stats_cache["shift_key"] = shift_key
            today_stats_cache["payload"] = response_payload
        return response_payload
    except Exception as e:
        with today_stats_cache_lock:
            cached = today_stats_cache.get("payload")
        if cached is not None:
            return cached
        switch_to_offline_sim_mode(f"today stats failed: {e}")
        return get_offline_sim_snapshot().get("stats")

# --- WebSocket Hub ---

@app.websocket("/ws/live")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    with active_clients_lock:
        active_clients.append(websocket)
        total = len(active_clients)
    print(f"[WS] Client Connected. Total: {total}")
    try:
        while True:
            # Just keep connection alive
            await websocket.receive_text()
    except WebSocketDisconnect:
        with active_clients_lock:
            if websocket in active_clients:
                active_clients.remove(websocket)
            total = len(active_clients)
        print(f"[WS] Client Disconnected. Total: {total}")

# --- Global Mappings (from HTML) ---
grade_map = {}
hum_map = {}

def load_sensor_mappings():
    global grade_map, hum_map
    try:
        # Re-parse the HTML to get fresh sensor/grade translations
        from bs4 import BeautifulSoup
        path = os.path.join(RESOURCE_ROOT, "data", "display_index_source.html")
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                soup = BeautifulSoup(f.read(), 'html.parser')
                react_div = soup.find('div', {'data-react-class':'Historic'})
                if react_div:
                    props = json.loads(react_div['data-react-props'])
                    sensors = props.get('sensors', {})
                    # Map as strings to match MongoDB format
                    grade_map = {str(g.get('mark_id')): g.get('name') for g in sensors.get('grades', []) if 'mark_id' in g}
                    hum_map = {str(h.get('mark_id')): h.get('name') for h in sensors.get('humiditys', []) if 'mark_id' in h}
                    print(f"[META] SENSOR MAPPINGS: {len(grade_map)} grades, {len(hum_map)} humidities.")
        else:
            print(f"[META] Warning: {path} not found.")
    except Exception as e:
        print(f"[META] Error loading mappings: {e}")

# --- Custom Serialization for Industrial Big Data (Advanced) ---
try:
    from bson.decimal128 import Decimal128
except:
    Decimal128 = None

class BsonEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, ObjectId): return str(o)
        if isinstance(o, datetime): return o.isoformat()
        if Decimal128 and isinstance(o, Decimal128): return float(str(o))
        return super().default(o)

def json_response(data):
    return Response(content=json.dumps(data, cls=BsonEncoder), media_type="application/json")

def normalize_api_host(raw_host: str) -> str:
    host = str(raw_host or "").strip()
    if not host:
        return "0.0.0.0"

    # Permite entradas como http://127.0.0.1:8000 o 127.0.0.1:8000
    host = re.sub(r"^https?://", "", host, flags=re.IGNORECASE)
    host = host.split("/", 1)[0].strip()
    if ":" in host and host.count(":") == 1:
        host = host.split(":", 1)[0].strip()

    # Si tras limpiar queda vacío, vuelve a publicar en red local.
    return host or "0.0.0.0"

@app.get("/api/sim/offline/state")
def get_offline_sim_state():
    return json_response(get_offline_sim_snapshot())

@app.post("/api/sim/offline/reset")
async def reset_offline_sim_state(request: Request):
    payload = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    seed = payload if isinstance(payload, dict) else {}
    with offline_sim_lock:
        offline_sim_state["stats"] = None
        offline_sim_state["bins_live"] = None
        offline_sim_state["packages_history"] = None
        offline_sim_state["meta"] = {
            "updated_at": datetime.now().isoformat(),
            "pulse_count": 0,
            "recent_pieces": [],
        }
    if seed:
        merge_offline_sim_state(seed)
    return json_response({"status": "ok", "mode": "offline_reset"})

@app.post("/api/sim/offline/pulse")
async def offline_sim_pulse(request: Request):
    payload = await request.json()
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Payload JSON invalido"})

    snapshot = merge_offline_sim_state(payload)
    piece_event = payload.get("piece_event") if isinstance(payload.get("piece_event"), dict) else None
    if piece_event is not None:
        if "created_at" not in piece_event:
            piece_event["created_at"] = datetime.now().isoformat()
        if "display_name" not in piece_event:
            product = piece_event.get("product") or {}
            length_obj = piece_event.get("length") or {}
            pname = product.get("name") or piece_event.get("name")
            lname = length_obj.get("name") or length_obj.get("nominal") or length_obj.get("value")
            if pname and lname:
                piece_event["display_name"] = f"{pname} {lname}"
            elif pname:
                piece_event["display_name"] = str(pname)
        if loop is not None:
            realtime_payload = json.dumps({"type": "piece_update", "data": piece_event}, cls=BsonEncoder)
            asyncio.run_coroutine_threadsafe(broadcast_realtime(realtime_payload), loop)

    return json_response({
        "status": "ok",
        "updated_at": (snapshot.get("meta") or {}).get("updated_at"),
        "pulse_count": (snapshot.get("meta") or {}).get("pulse_count"),
    })

# --- API Endpoints ---

@app.get("/api/reports/details")
def get_period_details(start: str, end: str, limit: int = 100, skip: int = 0):
    if db is None:
        return JSONResponse(status_code=503, content={"error": "Database unavailable"})

    try:
        start_dt = parse_iso_or_none(start)
        end_dt = parse_iso_or_none(end)
        if start_dt is None or end_dt is None:
            return JSONResponse(status_code=400, content={"error": "Invalid start/end datetime format"})
        if start_dt > end_dt:
            return JSONResponse(status_code=400, content={"error": "start must be <= end"})

        safe_limit = max(1, min(limit, 500))
        safe_skip = max(0, min(skip, 100000))

        s_dt = start_dt + timedelta(hours=UTC_OFFSET_HOURS)
        e_dt = end_dt + timedelta(hours=UTC_OFFSET_HOURS)
        
        update_product_catalog()
        load_sensor_mappings()

        pieces_data = []
        cursor = db.datalogger_products.find({"created_at": {"$gte": s_dt, "$lte": e_dt}}).sort("created_at", -1).skip(safe_skip).limit(safe_limit)
        
        for doc in cursor:
            try:
                p_id = str(doc.get('product_id'))
                p = product_catalog.get(p_id, {})
                s = doc.get('sensors', {})
                
                # Resolving Telemetry
                largo_val = extract_length(doc)
                
                # Sensor Mapping IDs
                g_id = str(s.get('grading_sensor', {}).get('mark_id') or '')
                h_id = str(s.get('moisture_sensor', {}).get('mark_id') or s.get('humidity_sensor', {}).get('mark_id') or '')

                pieces_data.append({
                    "id": str(doc["_id"]),
                    "fecha": (doc["created_at"] - timedelta(hours=UTC_OFFSET_HOURS)).strftime("%Y-%m-%d %H:%M:%S"),
                    "producto": extract_product_name(doc, product_catalog),
                    "espesor": s.get('thickness_sensor', {}).get('value') or p.get('thickness_nominal', 0),
                    "ancho": s.get('width_sensor', {}).get('value') or p.get('width_nominal', 0),
                    "largo": int(largo_val),
                    "grado": grade_map.get(g_id, p.get('grade', 'N/A')),
                    "humedad": hum_map.get(h_id, '---'),
                    "borde_lejano": s.get('edge_far_sensor', {}).get('value') or s.get('edge_sensor', {}).get('value') or '---',
                    "borde_cercano": s.get('edge_near_sensor', {}).get('value') or s.get('edge_sensor', {}).get('value') or '---',
                    "buzon": int(doc.get('bin_id') or 0) if doc.get('bin_id') is not None else None
                })
            except Exception as e:
                print(f"[API WARN] Piece {doc.get('_id')} error: {e}")
                continue
                
        response_data = {"count": len(pieces_data), "limit": safe_limit, "skip": safe_skip, "pieces": pieces_data}
        return Response(content=json.dumps(response_data, cls=BsonEncoder), media_type="application/json")
    except Exception as e:
        import traceback
        print(f"[API ERROR] {traceback.format_exc()}")
        return Response(content=json.dumps({"error": str(e)}), status_code=500, media_type="application/json")

@app.get("/api/reports/export")
def export_excel(start: str, end: str):
    """Generates the premium excel report with all rescued sensors."""
    if db is None:
        return Response(content="Database unavailable", status_code=503)

    try:
        import pandas as pd
        import io
        from fastapi.responses import StreamingResponse
        
        start_dt = parse_iso_or_none(start)
        end_dt = parse_iso_or_none(end)
        if start_dt is None or end_dt is None:
            return Response(content="Invalid start/end datetime format", status_code=400)
        if start_dt > end_dt:
            return Response(content="start must be <= end", status_code=400)

        s_dt = start_dt + timedelta(hours=UTC_OFFSET_HOURS)
        e_dt = end_dt + timedelta(hours=UTC_OFFSET_HOURS)
        
        update_product_catalog()
        load_sensor_mappings()
        
        _projection = {
            "created_at": 1,
            "product_id": 1,
            "bin_id": 1,
            "reject": 1,
            "measured_length": 1,
            "length": 1,
            "product.name": 1,
            "product.product_name": 1,
            "product.description": 1,
            "product.thickness_nominal": 1,
            "product.thickness": 1,
            "product.width_nominal": 1,
            "product.width": 1,
            "product.grade": 1,
            "sensors.thickness_sensor.value": 1,
            "sensors.width_sensor.value": 1,
            "sensors.grading_sensor.mark_id": 1,
            "sensors.moisture_sensor.mark_id": 1,
            "sensors.humidity_sensor.mark_id": 1,
            "sensors.edge_far_sensor.value": 1,
            "sensors.edge_near_sensor.value": 1,
        }
        cursor = db.datalogger_products.find(
            {"created_at": {"$gte": s_dt, "$lte": e_dt}},
            _projection
        ).sort("created_at", 1)
        
        recs = []
        for doc in cursor:
            p_id = str(doc.get('product_id'))
            p = product_catalog.get(p_id, {})
            s = doc.get('sensors', {})
            l_val = extract_length(doc)
            espesor_val = s.get('thickness_sensor', {}).get('value') or p.get('thickness_nominal', 0)
            ancho_val = s.get('width_sensor', {}).get('value') or p.get('width_nominal', 0)
            borde_lejano_val = s.get('edge_far_sensor', {}).get('value') or '---'
            borde_cercano_val = s.get('edge_near_sensor', {}).get('value') or '---'
            volumen_borde_lejano = calc_borde_volume_m3(borde_lejano_val, ancho_val, espesor_val)
            volumen_borde_cercano = calc_borde_volume_m3(borde_cercano_val, ancho_val, espesor_val)
            
            recs.append({
                "FECHA/HORA": (doc["created_at"] - timedelta(hours=UTC_OFFSET_HOURS)).strftime("%Y-%m-%d %H:%M:%S"),
                "PRODUCTO": extract_product_name(doc, product_catalog),
                "ESPESOR [mm]": espesor_val,
                "ANCHO [mm]": ancho_val,
                "LARGO [mm]": int(l_val),
                "GRADO": grade_map.get(str(s.get('grading_sensor', {}).get('mark_id')), p.get('grade', 'N/A')),
                "HUMEDAD": hum_map.get(str(s.get('moisture_sensor', {}).get('mark_id')), '---'),
                "B. LEJANO [mm]": borde_lejano_val,
                "B. CERCANO [mm]": borde_cercano_val,
                "VOL B. LEJANO [m3]": volumen_borde_lejano,
                "VOL B. CERCANO [m3]": volumen_borde_cercano,
                "BUZÓN": int(doc.get('bin_id') or 0) if doc.get('bin_id') is not None else '',
                "RECHAZADO": "SÍ" if doc.get('reject') else "NO"
            })
            
        if not recs: return Response(content="No data", status_code=404)
        
        df = pd.DataFrame(recs)
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Detalle DryMill 2.0')
            
        output.seek(0)
        return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  headers={"Content-Disposition": f"attachment; filename=Reporte_DryMill_2.0_{start[:10]}.xlsx"})
    except Exception as e:
        return Response(content=str(e), status_code=500)

# --- Startup ---

@app.on_event("startup")
async def startup_event():
    global loop
    loop = asyncio.get_running_loop()
    update_product_catalog()
    load_sensor_mappings() 
    # Start DB Poller bridge
    if not DEMO_MODE and db is not None:
        threading.Thread(target=run_db_poll_bridge, daemon=True).start()
    # Start raw counter bridge (outside MongoDB)
    if RAW_COUNTER_ENABLED:
        threading.Thread(target=run_raw_piece_counter_bridge, daemon=True).start()


@app.get("/api/pieces/raw-counter")
def get_raw_pieces_counter(minutes: int = 60):
    """
    Exclusive raw piece counter that does not query MongoDB.
    Data source: live STOMP events (scanner/broker stream).
    """
    safe_minutes = max(1, min(minutes, 24 * 60))
    now_dt = datetime.now()

    with raw_counter_lock:
        buckets = dict(raw_counter_state.get("minute_buckets") or {})
        connected = bool(raw_counter_state.get("connected"))
        started_at = raw_counter_state.get("started_at")
        last_event_at = raw_counter_state.get("last_event_at")
        last_error = raw_counter_state.get("last_error")
        total = int(raw_counter_state.get("total") or 0)
        topics = list(raw_counter_state.get("topics") or [])
        recent_events = list(raw_counter_state.get("recent_events") or [])

    cutoff = now_dt - timedelta(minutes=safe_minutes)
    series = []
    window_count = 0
    for minute_key in sorted(buckets.keys()):
        dt_key = parse_iso_or_none(minute_key)
        if not isinstance(dt_key, datetime):
            continue
        if dt_key < cutoff:
            continue
        cnt = int(buckets.get(minute_key) or 0)
        window_count += cnt
        series.append({"minute": minute_key, "count": cnt})

    events_per_min = (window_count / safe_minutes) if safe_minutes > 0 else 0.0
    return {
        "status": "ok",
        "source": "stomp_raw",
        "mongo_used": False,
        "window_minutes": safe_minutes,
        "window_count": window_count,
        "events_per_min": round(events_per_min, 2),
        "total_since_start": total,
        "connected": connected,
        "topics": topics,
        "started_at": started_at.isoformat() if isinstance(started_at, datetime) else None,
        "last_event_at": last_event_at.isoformat() if isinstance(last_event_at, datetime) else None,
        "last_error": last_error,
        "series": series,
        "recent_events": recent_events,
    }


@app.get("/api/pieces/counter-calibration")
def get_counter_calibration(minutes: int = 60):
    """
    Modo calibración: compara contador STOMP (todas las piezas que cruzan el scanner)
    vs MongoDB accepted (stop!=True AND reject!=True) por ventana de tiempo.

    Campos rescatables del evento STOMP por pieza:
      - created_at  → fecha/hora local (UTC - offset)  ← se puede usar en indicadores_en_linea
      - reject       → pieza rechazada (bool)
      - stop         → línea detenida (bool)
      - bin_id       → buzón destino
      - grade_id     → mark_id del grader (0-14)
      - thickness    → espesor real (mm, sensor)
      - width        → ancho real (mm, sensor)
    """
    safe_minutes = max(5, min(minutes, 24 * 60))
    now_dt = datetime.now()
    cutoff_local = now_dt - timedelta(minutes=safe_minutes)

    # 1. Buckets STOMP para la ventana
    with raw_counter_lock:
        stomp_buckets = dict(raw_counter_state.get("minute_buckets") or {})
        connected = bool(raw_counter_state.get("connected"))
        last_error = raw_counter_state.get("last_error")

    stomp_window: Dict[str, int] = {}
    for key, cnt in stomp_buckets.items():
        dt_key = parse_iso_or_none(key)
        if not isinstance(dt_key, datetime):
            continue
        # Normalizar a naive local si era UTC-aware
        if getattr(dt_key, "tzinfo", None) is not None:
            dt_key = dt_key.replace(tzinfo=None) - timedelta(hours=UTC_OFFSET_HOURS)
        if dt_key >= cutoff_local:
            stomp_window[key] = int(cnt or 0)
    stomp_window_total = sum(stomp_window.values())

    # 2. MongoDB accepted pieces agrupadas por minuto para la misma ventana
    mongo_window: Dict[str, int] = {}
    mongo_window_total = 0
    mongo_error = None
    if db is not None:
        try:
            utc_cutoff = cutoff_local + timedelta(hours=UTC_OFFSET_HOURS)
            utc_now = now_dt + timedelta(hours=UTC_OFFSET_HOURS)
            epoch = datetime(1970, 1, 1)
            # MongoDB 3.4-compatible: subtract epoch to get ms, floor to minute, re-multiply
            pipeline = [
                {"$match": {
                    "created_at": {"$gte": utc_cutoff, "$lte": utc_now},
                    "stop": {"$ne": True},
                    "reject": {"$ne": True},
                }},
                {"$group": {
                    "_id": {
                        "$multiply": [
                            {"$floor": {"$divide": [
                                {"$subtract": ["$created_at", epoch]},
                                60000
                            ]}},
                            60000
                        ]
                    },
                    "count": {"$sum": 1}
                }},
            ]
            for doc in db.datalogger_products.aggregate(pipeline):
                ms = doc.get("_id")
                if ms is None:
                    continue
                local_dt = epoch + timedelta(milliseconds=int(ms)) - timedelta(hours=UTC_OFFSET_HOURS)
                minute_key = local_dt.strftime("%Y-%m-%dT%H:%M")
                cnt = int(doc.get("count") or 0)
                mongo_window[minute_key] = cnt
                mongo_window_total += cnt
        except Exception as exc:
            mongo_error = str(exc)

    # 3. Unir en series por minuto
    all_keys = sorted(set(list(stomp_window.keys()) + list(mongo_window.keys())))
    series = []
    for key in all_keys:
        raw = stomp_window.get(key, 0)
        mongo = mongo_window.get(key, 0)
        delta = raw - mongo
        base = max(mongo, 1)
        delta_pct = round(abs(delta) / base * 100, 1)
        series.append({
            "minute": key,
            "stomp_raw": raw,
            "mongo_accepted": mongo,
            "delta": delta,
            "delta_pct": delta_pct,
            "alert": delta_pct > 5 and mongo > 0,
        })

    # 4. Resumen global
    overall_delta = stomp_window_total - mongo_window_total
    overall_pct = round(abs(overall_delta) / max(mongo_window_total, 1) * 100, 1) if mongo_window_total > 0 else None

    return {
        "status": "ok",
        "window_minutes": safe_minutes,
        "stomp_connected": connected,
        "stomp_last_error": last_error,
        "stomp_window_total": stomp_window_total,
        "mongo_accepted_total": mongo_window_total,
        "mongo_available": db is not None,
        "mongo_error": mongo_error,
        "delta": overall_delta,
        "delta_pct": overall_pct,
        "alert": overall_pct is not None and overall_pct > 5 and mongo_window_total > 0,
        "series": series,
        # Documentar qué campos se rescatan de STOMP para uso en indicadores_en_linea
        "fields_available": [
            {"field": "created_at", "local_key": "at",       "desc": "Fecha/hora local (UTC-offset). Usable en indicadores_en_linea como timestamp de pieza"},
            {"field": "reject",     "local_key": "reject",   "desc": "Pieza rechazada. Filtrar: reject!=True para aceptadas"},
            {"field": "stop",       "local_key": "stop",     "desc": "Línea detenida al pasar la pieza"},
            {"field": "bin_id",     "local_key": "bin_id",   "desc": "Buzón destino — equivalente a indicadores de buzón"},
            {"field": "sensors.grading_sensor.mark_id", "local_key": "grade_id", "desc": "Grado asignado (0=x, 1..14 según tabla)"},
            {"field": "sensors.thickness_sensor.value", "local_key": "thickness", "desc": "Espesor real medido por sensor (mm)"},
            {"field": "sensors.width_sensor.value",     "local_key": "width",    "desc": "Ancho real medido por sensor (mm)"},
        ],
        "note": "stomp_raw=piezas detectadas por scanner; mongo_accepted=stop!=True AND reject!=True en MongoDB",
    }


@app.get("/api/reports/summary")
def get_period_summary(start: str, end: str):
    """Universal Summary Calculator for any period (Arauco Style).
       Auto-adjusts for UTC-0 (Tisa Server) vs. Local Time (-3)."""
    try:
        # 1. Parse & Adjust for Timezone (Local -3 -> UTC-0)
        start_dt = parse_iso_or_none(start)
        end_dt = parse_iso_or_none(end)
        if start_dt is None or end_dt is None:
            return JSONResponse(status_code=400, content={"error": "Invalid start/end datetime format"})
        if start_dt > end_dt:
            return JSONResponse(status_code=400, content={"error": "start must be <= end"})

        if db is None:
            duration_min = max(1, int((end_dt - start_dt).total_seconds() / 60))
            return {
                "status": "ok",
                "degraded_mode": True,
                "source": "offline_no_db",
                "period": {"start": start, "end": end, "adj_start": start_dt.isoformat()},
                "metrics": {
                    "total_pieces": 0,
                    "reject_count": 0,
                    "reject_percent": 0.0,
                    "vol_production_m3": 0.0,
                    "ppm": 0.0,
                    "duration_min": duration_min,
                    "yield_percent": 0.0,
                    "accepted_pieces": 0,
                    "staker2_pieces": 0,
                    "staker2_usage_percent": 0.0,
                    "stacker2_pieces": 0,
                    "stacker2_usage_percent": 0.0,
                    "stacker1_layers_effective": 0.0,
                    "stacker1_layers_target": 0.0,
                    "stacker1_stacking_effectiveness_percent": 0.0,
                    "stacker1_packages_closed": 0,
                    "stacker1_packages_complete": 0,
                    "stacker1_packages_partial": 0,
                    "fo_percent": 0.0,
                    "fo_method": "offline_no_db",
                    "fo_potential_minutes_total": 0.0,
                    "fo_restriction_lpm_avg": 0.0,
                    "fo_restriction_bottleneck_counts": {},
                    "fo_restricciones_config_file": FO_RESTRICCIONES_CONFIG_FILE,
                    "udo_percent": 0.0,
                    "uso_percent": 0.0,
                    "usage_percent": 0.0,
                    "ritmo_percent": 0.0,
                    "ritmo_real_ppm": 0.0,
                    "line_fill_percent": 0.0,
                    "line_fill_lost_pieces": 0.0,
                    "dead_time_minutes_total": 0.0,
                    "dead_time_minutes_fault": 0.0,
                    "dead_time_minutes_manual": 0.0,
                    "wood_shortage_minutes": 0.0,
                    "wood_shortage_events": 0,
                    "alimentacion_minutes": 0.0,
                    "tiempo_muerto_minutes": 0.0,
                    "target_lpm": 0.0,
                    "target_lpm_dynamic": 0.0,
                    "target_lpm_base": 0.0,
                },
            }

        s_dt = start_dt + timedelta(hours=UTC_OFFSET_HOURS)
        e_dt = end_dt + timedelta(hours=UTC_OFFSET_HOURS)
        
        # 2. Aggregation Pipeline (Work on Server)
        pipeline = [
            {"$match": {"created_at": {"$gte": s_dt, "$lte": e_dt}}},
            {"$group": {
                "_id": "$product_id",
                "count": {"$sum": 1},
                "rejects": {"$sum": {"$cond": ["$reject", 1, 0]}},
                "total_vol": {
                    "$sum": {
                        "$divide": [
                            {"$multiply": [
                                {"$ifNull": ["$product.width.nominal", {"$ifNull": ["$product.width", 0]}]},
                                {"$ifNull": ["$product.thickness.nominal", {"$ifNull": ["$product.thickness", 0]}]},
                                {"$ifNull": ["$length.nominal", {"$ifNull": ["$measured_length", 0]}]}
                            ]},
                            1000000000.0
                        ]
                    }
                }
            }}
        ]
        
        results = list(db.datalogger_products.aggregate(pipeline))
        
        # 3. Process with Catalog for Volumes
        update_product_catalog()
        total_pzas = 0
        rejects_pzas = 0
        vol_prod = 0.0
        piece_timestamps = []
        escuadria_counts = {}
        accepted_piece_specs = []
        
        for res in results:
            p_count = res.get("count", 0)
            p_rejs = res.get("rejects", 0)
            p_vol = res.get("total_vol", 0.0)
            
            total_pzas += p_count
            rejects_pzas += p_rejs
            vol_prod += p_vol

        piece_cursor = db.datalogger_products.find(
            {"created_at": {"$gte": s_dt, "$lte": e_dt}},
            {
                "_id": 0,
                "created_at": 1,
                "reject": 1,
                "stop": 1,
                "product.width_nominal": 1,
                "product.thickness_nominal": 1,
                "product.width": 1,
                "product.thickness": 1,
                "product.name": 1,
                "product.product_name": 1,
                "product.description": 1,
            },
        ).sort("created_at", 1)

        for doc in piece_cursor:
            is_reject = doc.get("reject") is True
            created_at = doc.get("created_at")
            if (not is_reject) and doc.get("stop") is not True and isinstance(created_at, datetime):
                piece_timestamps.append(created_at)

            if (not is_reject) and doc.get("stop") is not True:
                piece_spec = _safe_piece_dims_for_restriction(doc)
                if piece_spec is not None:
                    accepted_piece_specs.append(piece_spec)

            if is_reject:
                continue

            p = doc.get("product") or {}
            w_nom = safe_float(p.get("width_nominal") or p.get("width"))
            t_nom = safe_float(p.get("thickness_nominal") or p.get("thickness"))
            prod_name = p.get("name") or p.get("product_name") or p.get("description")
            esc_key = extract_escuadria_from_name(prod_name)
            if not esc_key:
                esc_key = normalize_escuadria_key(t_nom, w_nom)
            if esc_key:
                escuadria_counts[esc_key] = escuadria_counts.get(esc_key, 0) + 1

        accepted_pzas = max(0, total_pzas - rejects_pzas)
        staker2_pzas = db.datalogger_products.count_documents({
            "created_at": {"$gte": s_dt, "$lte": e_dt},
            "reject": {"$ne": True},
            "bin_id": 33,
        })
        staker2_usage_percent = (staker2_pzas / accepted_pzas * 100.0) if accepted_pzas > 0 else 0.0

        # KPI Stacker 1: layers efectivos vs layers objetivo en paquetes descargados.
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
                        "created_at": {"$gte": s_dt, "$lte": e_dt},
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
                {"$limit": 1000},
            ]
            stacker1_rows = list(db.datalogger_products.aggregate(stacker1_pipeline, allowDiskUse=True))

            active_pkg_ids = set(
                d.get("package_id")
                for d in db.bin_statuses.find(
                    {"bin_id": {"$gte": 1, "$lte": 30}},
                    {"package_id": 1},
                )
                if d.get("package_id")
            )

            closed_rows = [r for r in stacker1_rows if r.get("_id") not in active_pkg_ids]
            stacker1_packages_closed = len(closed_rows)

            for r in closed_rows:
                cfg_layers = safe_float(r.get("cfg_layers"))
                cfg_qty = safe_float(r.get("cfg_qty"))
                pieces = safe_float(r.get("pieces"))
                if cfg_layers <= 0 or cfg_qty <= 0:
                    continue

                layers_eff = pieces * cfg_layers / cfg_qty
                stacker1_layers_effective += layers_eff
                stacker1_layers_target += cfg_layers

                if pieces >= (0.95 * cfg_qty):
                    stacker1_packages_complete += 1
                else:
                    stacker1_packages_partial += 1

            if stacker1_layers_target > 0:
                stacker1_stacking_effectiveness_percent = (
                    stacker1_layers_effective / stacker1_layers_target * 100.0
                )
        except Exception as stacker1_exc:
            print(f"[API] stacker1 KPI warning: {stacker1_exc}")

        duration_min = max(1, (e_dt - s_dt).total_seconds() / 60)

        potential_table = load_escuadria_potential_table()
        fo_restricciones_cfg = load_fo_restricciones_config()
        target_lpm_base = round_lpm(potential_table.get("base_lpm") or 140)
        weighted_sum = 0.0
        weighted_count = 0
        for esc_key, cnt in escuadria_counts.items():
            pot_lpm, _ = calc_potential_lpm_for_escuadria(esc_key, potential_table, target_lpm_base)
            weighted_sum += safe_float(pot_lpm) * safe_float(cnt)
            weighted_count += safe_float(cnt)

        target_lpm_dynamic = round_lpm((weighted_sum / weighted_count) if weighted_count > 0 else target_lpm_base)
        target_lpm = max(1.0, target_lpm_dynamic)

        dead_time_stats = get_dead_time_stats(s_dt, e_dt)
        empty_line_stats = get_empty_line_stats(
            piece_timestamps,
            target_lpm,
            utc_start=s_dt,
            utc_end=e_dt,
            colacion_start=None,
            colacion_end=None,
        )

        effective_minutes = safe_float(duration_min)
        available_minutes = max(0.0, effective_minutes - safe_float(dead_time_stats.get("total_minutes")) - safe_float(empty_line_stats.get("wood_shortage_minutes")))
        usage_percent = (available_minutes / effective_minutes * 100.0) if effective_minutes > 0 else 0.0
        ritmo_real_ppm = (accepted_pzas / available_minutes) if available_minutes > 0 else 0.0
        ritmo_percent = (ritmo_real_ppm / target_lpm * 100.0) if target_lpm > 0 else 0.0
        fo_percent = (usage_percent * ritmo_percent) / 100.0

        # Alineacion con planilla (sin SAP): FO por sumatoria de tiempo potencial por pieza.
        fo_breakdown = calc_tisa_multirestriction_fo(
            accepted_piece_specs,
            potential_table,
            turno_name="summary",
            params=fo_restricciones_cfg,
        )
        fo_potential_minutes_total = safe_float(fo_breakdown.get("potential_minutes_total"))
        fo_restriction_lpm_avg = safe_float(fo_breakdown.get("restriction_lpm_avg"))
        if fo_potential_minutes_total > 0 and effective_minutes > 0:
            machine_minutes = max(0.0, effective_minutes)
            machine_minus_dead = max(0.0, machine_minutes - safe_float(dead_time_stats.get("total_minutes")))
            fo_percent = (fo_potential_minutes_total / machine_minutes * 100.0) if machine_minutes > 0 else 0.0
            usage_percent = (machine_minus_dead / machine_minutes * 100.0) if machine_minutes > 0 else 0.0
            ritmo_percent = (fo_potential_minutes_total / machine_minus_dead * 100.0) if machine_minus_dead > 0 else 0.0
            ritmo_real_ppm = (accepted_pzas / machine_minus_dead) if machine_minus_dead > 0 else 0.0
        line_fill_lost_pieces = max(0.0, safe_float(empty_line_stats.get("wood_shortage_minutes"))) * target_lpm
        line_fill_total_opportunity = safe_float(total_pzas) + line_fill_lost_pieces
        line_fill_percent = (safe_float(total_pzas) / line_fill_total_opportunity * 100.0) if line_fill_total_opportunity > 0 else 0.0
        
        return {
            "period": {"start": start, "end": end, "adj_start": s_dt.isoformat()},
            "metrics": {
                "total_pieces": total_pzas,
                "reject_count": rejects_pzas,
                "reject_percent": round((rejects_pzas/total_pzas*100), 1) if total_pzas > 0 else 0,
                "vol_production_m3": round(vol_prod, 2),
                "ppm": round(total_pzas / duration_min, 1),
                "duration_min": int(duration_min),
                "yield_percent": round((100 - (rejects_pzas/total_pzas*100)), 1) if total_pzas > 0 else 0,
                "accepted_pieces": accepted_pzas,
                "staker2_pieces": int(staker2_pzas),
                "staker2_usage_percent": round(staker2_usage_percent, 2),
                "stacker2_pieces": int(staker2_pzas),
                "stacker2_usage_percent": round(staker2_usage_percent, 2),
                "stacker1_layers_effective": round(stacker1_layers_effective, 2),
                "stacker1_layers_target": round(stacker1_layers_target, 2),
                "stacker1_stacking_effectiveness_percent": round(stacker1_stacking_effectiveness_percent, 2),
                "stacker1_packages_closed": int(stacker1_packages_closed),
                "stacker1_packages_complete": int(stacker1_packages_complete),
                "stacker1_packages_partial": int(stacker1_packages_partial),
                "fo_percent": round(fo_percent, 3),
                "fo_method": "tisa_multirestriccion_sin_sap",
                "fo_potential_minutes_total": round(fo_potential_minutes_total, 3),
                "fo_restriction_lpm_avg": round(fo_restriction_lpm_avg, 3),
                "fo_restriction_bottleneck_counts": fo_breakdown.get("bottleneck_counts") or {},
                "fo_restricciones_config_file": FO_RESTRICCIONES_CONFIG_FILE,
                "udo_percent": round(usage_percent, 3),
                "uso_percent": round(usage_percent, 3),
                "usage_percent": round(usage_percent, 3),
                "ritmo_percent": round(ritmo_percent, 3),
                "ritmo_real_ppm": round(ritmo_real_ppm, 3),
                "line_fill_percent": round(line_fill_percent, 3),
                "line_fill_lost_pieces": round(line_fill_lost_pieces, 2),
                "dead_time_minutes_total": round(safe_float(dead_time_stats.get("total_minutes")), 3),
                "dead_time_minutes_fault": round(safe_float(dead_time_stats.get("fault_minutes")), 3),
                "dead_time_minutes_manual": round(safe_float(dead_time_stats.get("manual_minutes")), 3),
                "wood_shortage_minutes": round(safe_float(empty_line_stats.get("wood_shortage_minutes")), 3),
                "wood_shortage_events": int(safe_float(empty_line_stats.get("wood_shortage_events"))),
                "alimentacion_minutes": round(safe_float(empty_line_stats.get("wood_shortage_minutes")), 3),
                "tiempo_muerto_minutes": round(safe_float(dead_time_stats.get("total_minutes")), 3),
                "target_lpm": round_lpm(target_lpm),
                "target_lpm_dynamic": round_lpm(target_lpm_dynamic),
                "target_lpm_base": round_lpm(target_lpm_base)
            }
        }
    except Exception as e:
        import traceback
        print(f"[API] Error: {traceback.format_exc()}")
        return JSONResponse(status_code=500, content={"error": str(e)})

# --- Bins Analysis API ---

@app.get("/api/reports/bins")
def get_bins_summary(start: str, end: str):
    """Calculates volume per bin for a given period."""
    if db is None:
        return JSONResponse(status_code=503, content={"error": "Database unavailable"})

    if DEMO_MODE:
        return {
            "bins": [
                {"bin_id": "1", "pieces": 450, "volume_m3": 12.45, "percent": 15.2, "products_breakdown": [{"name": "CHINA 45x175 COL 3660", "cant": 320}, {"name": "CHINA 45x175 COL 3350", "cant": 130}]},
                {"bin_id": "2", "pieces": 820, "volume_m3": 24.12, "percent": 29.5, "products_breakdown": [{"name": "CHINA 45x175 COL 4270", "cant": 440}, {"name": "CHINA 45x175 COL 3660", "cant": 380}]},
                {"bin_id": "3", "pieces": 310, "volume_m3": 8.56, "percent": 10.4, "products_breakdown": [{"name": "CHINA 45x175 COL 3050", "cant": 310}]},
                {"bin_id": "7", "pieces": 1100, "volume_m3": 31.25, "percent": 38.1, "products_breakdown": [{"name": "CHINA 45x175 COL 3660", "cant": 530}, {"name": "CHINA 45x175 COL 3960", "cant": 570}]},
                {"bin_id": "SIN BIN", "pieces": 210, "volume_m3": 5.48, "percent": 6.7, "products_breakdown": [{"name": "Sin clasificar", "cant": 210}]}
            ],
            "total_volume_m3": 81.86,
            "period": {"start": start, "end": end}
        }
    try:
        # Timezone Adjustment (Local -3 -> UTC-0)
        start_dt = parse_iso_or_none(start)
        end_dt = parse_iso_or_none(end)
        if start_dt is None or end_dt is None:
            return JSONResponse(status_code=400, content={"error": "Invalid start/end datetime format"})
        if start_dt > end_dt:
            return JSONResponse(status_code=400, content={"error": "start must be <= end"})

        s_dt = start_dt + timedelta(hours=UTC_OFFSET_HOURS)
        e_dt = end_dt + timedelta(hours=UTC_OFFSET_HOURS)
        
        update_product_catalog()
        
        query = {
            "created_at": {"$gte": s_dt, "$lte": e_dt},
            "reject": {"$ne": True},
            "bin_id": {"$ne": None}
        }

        bins_data = {}
        total_vol = 0.0
        cursor = db.datalogger_products.find(query)
        for doc in cursor:
            bin_id_str = str(doc.get("bin_id"))
            product_name = extract_product_name(doc, product_catalog)
            if not product_name:
                product_name = "Sin clasificar"

            sensors = doc.get("sensors") or {}
            p_obj = doc.get("product") or {}
            width = sensors.get("width_sensor", {}).get("value") or p_obj.get("width_nominal") or safe_float((p_obj.get("width") or {}).get("nominal"))
            thickness = sensors.get("thickness_sensor", {}).get("value") or p_obj.get("thickness_nominal") or safe_float((p_obj.get("thickness") or {}).get("nominal"))
            length = extract_length(doc)
            vol = (safe_float(width) * safe_float(thickness) * safe_float(length)) / 1000000000.0

            if bin_id_str not in bins_data:
                bins_data[bin_id_str] = {
                    "bin_id": bin_id_str,
                    "pieces": 0,
                    "volume_m3": 0.0,
                    "products_counter": {},
                }

            bins_data[bin_id_str]["pieces"] += 1
            bins_data[bin_id_str]["volume_m3"] += vol
            bins_data[bin_id_str]["products_counter"][product_name] = bins_data[bin_id_str]["products_counter"].get(product_name, 0) + 1
            total_vol += vol
            
        # Format results and round
        final_list = []
        for b_id, data in bins_data.items():
            data["volume_m3"] = round(data["volume_m3"], 3)
            data["percent"] = round((data["volume_m3"] / total_vol * 100), 1) if total_vol > 0 else 0
            products_breakdown = [
                {"name": name, "cant": int(count)}
                for name, count in sorted((data.get("products_counter") or {}).items(), key=lambda item: item[1], reverse=True)
            ]
            data["products_breakdown"] = products_breakdown[:15]
            data.pop("products_counter", None)
            final_list.append(data)
            
        # Sort by bin_id (numeric if possible)
        try:
            final_list = sorted(final_list, key=lambda x: int(x['bin_id']) if x['bin_id'].isdigit() else 999)
        except:
             final_list = sorted(final_list, key=lambda x: x['bin_id'])
        
        return {
            "bins": final_list,
            "total_volume_m3": round(total_vol, 3),
            "period": {"start": start, "end": end}
        }
    except Exception as e:
        import traceback
        print(f"[API ERROR] /api/reports/bins: {traceback.format_exc()}")
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.get("/api/reports/bins_live")
def get_bins_live():
    """Fetches real-time bin status directly from Tisa's bin_statuses collection."""
    if db is None:
        if DEMO_MODE:
            return get_offline_sim_snapshot().get("bins_live")
        return JSONResponse(status_code=503, content={"error": "Database unavailable"})

    if DEMO_MODE:
        return get_offline_sim_snapshot().get("bins_live")
    
    try:
        # Traer todos los buzones activos o habilitados
        bins_cursor = db.bin_statuses.find()
        bins_data = []
        total_vol = 0.0
        
        for b in bins_cursor:
            bin_id = str(b.get("bin_id", "0"))
            products = b.get("products", [])
            sort_info = b.get("sort", {}).get("products", [])
            
            # Map dimensions by "Product Name + Length Name"
            dim_map = {}
            for sp in sort_info:
                try:
                    p_name = sp["product"]["name"]
                    l_name = sp["length"]["name"]
                    full_name = f"{p_name} {l_name}"
                    
                    # Recuperar medidas nominales para aproximación estática del buzón
                    w_dict = sp["product"].get("width", {})
                    t_dict = sp["product"].get("thickness", {})
                    l_dict = sp.get("length", {})
                    
                    w = w_dict.get("nominal", 0)
                    t = t_dict.get("nominal", 0)
                    l = l_dict.get("nominal", 0)
                    dim_map[full_name] = (w, t, l)
                except Exception:
                    continue
            
            bin_pieces = 0
            bin_vol = 0.0
            
            # Recopilar detalle de productos para el frontend
            products_detail = []
            for p in products:
                cant = p.get("cant", 0)
                if cant > 0:
                    bin_pieces += cant
                    name = p.get("name", "")
                    products_detail.append({"name": name, "cant": cant})
                    dims = dim_map.get(name)
                    if dims:
                        w, t, l = dims
                        bin_vol += (cant * w * t * l) / 1000000000.0
            
            # Siempre reportar el buzón al frontend para que decida cómo dibujarlo (vacío, espera, deshabilitado)
            bins_data.append({
                "bin_id": bin_id,
                "pieces": bin_pieces,
                "volume_m3": round(bin_vol, 3),
                "fill_percentage": round(b.get("fill_percentage", 0.0), 1),
                "sort_name": b.get("sort", {}).get("name", "Sin asignar"),
                "status": b.get("status", "Desconocido"),
                "enabled": b.get("enabled", False),
                "products_breakdown": products_detail
            })
            total_vol += bin_vol
                
        # Calculate percentages
        for data in bins_data:
            data["percent"] = round((data["volume_m3"] / total_vol * 100), 1) if total_vol > 0 else 0
            
        bins_data = sorted(bins_data, key=lambda x: int(x['bin_id']) if x['bin_id'].isdigit() else 999)
        
        return {
            "bins": bins_data,
            "total_volume_m3": round(total_vol, 3),
            "period": {"start": "EN LÍNEA", "end": "AHORA"}
        }
        
    except Exception as e:
        import traceback
        print(f"[API ERROR] /api/reports/bins_live: {traceback.format_exc()}")
        switch_to_offline_sim_mode(f"bins_live failed: {e}")
        return get_offline_sim_snapshot().get("bins_live")


@app.get("/api/corte-programa/plan")
def get_program_cut_plan(max_lines: int = 4):
    """Genera un plan recomendado de completación para corte de programa."""
    if db is None:
        return JSONResponse(status_code=503, content={"error": "Database unavailable"})

    safe_lines = 4 if max_lines >= 4 else 3
    runtime_now = datetime.now()
    quiet_window = is_operations_quiet_window(runtime_now)

    def classify_type(name_value, bin_id):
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

    def grade_to_rank(grade_value):
        try:
            return int(str(grade_value))
        except Exception:
            return 99

    try:
        raw_bins = list(db.bin_statuses.find())
        if not raw_bins:
            return json_response({
                "generated_at": datetime.now().isoformat(),
                "max_lines": safe_lines,
                "stacker2": {"bin_id": 33, "status": "Sin datos", "action": "Sin datos disponibles de buzones."},
                "rules": [],
                "lines": [],
                "steps": [],
            })

        lines = []
        stacker2_snapshot = None

        for b in raw_bins:
            bin_id = int(safe_float(b.get("bin_id")))
            fill = round(safe_float(b.get("fill_percentage")), 1)
            status = str(b.get("status") or "").lower()
            enabled = bool(b.get("enabled", False))

            products_in_bin = b.get("products") or []
            pieces = sum(int(safe_float(p.get("cant"))) for p in products_in_bin)

            sort_products = ((b.get("sort") or {}).get("products") or [])
            sort_products = [sp for sp in sort_products if isinstance(sp, dict)]
            sort_products = sorted(sort_products, key=lambda sp: safe_float((sp.get("length") or {}).get("nominal")), reverse=True)
            top_sort = sort_products[0] if sort_products else {}

            prod_obj = top_sort.get("product") or {}
            length_obj = top_sort.get("length") or {}

            grade = (prod_obj.get("grade") or {}).get("name") or "-"
            length_mm = int(round(safe_float(length_obj.get("nominal") or length_obj.get("value"))))
            product_name = str(prod_obj.get("name") or (products_in_bin[0].get("name") if products_in_bin else "Sin producto"))
            quality_type = classify_type(product_name, bin_id)

            item = {
                "bin_id": bin_id,
                "fill_percentage": fill,
                "pieces": pieces,
                "status": status,
                "enabled": enabled,
                "grade": str(grade),
                "length_mm": length_mm if length_mm > 0 else None,
                "product_name": product_name,
                "quality_type": quality_type,
                "is_stacker2": bin_id == 33,
            }

            if bin_id == 33:
                stacker2_snapshot = item

            # Solo candidatos viables para cierre en línea
            if enabled and pieces > 0 and fill > 0:
                lines.append(item)

        class_rank = {"Normal": 0, "COL": 1, "Rechazo": 2}
        ranked = sorted(
            lines,
            key=lambda x: (
                0 if x["is_stacker2"] else 1,
                class_rank.get(x["quality_type"], 9),
                grade_to_rank(x["grade"]),
                -(x.get("length_mm") or 0),
                abs(100.0 - x["fill_percentage"]),
            )
        )

        selected = ranked[:safe_lines]

        plan_lines = []
        for idx, r in enumerate(selected, start=1):
            fill = r["fill_percentage"]
            if fill >= 100:
                action = "Evacuar de inmediato y cerrar paquete"
            elif fill >= 92:
                action = "Completar y cerrar en prioridad alta"
            elif fill >= 75:
                action = "Mantener línea activa para completar pronto"
            else:
                action = "Avance controlado; priorizar después de los más cercanos al cierre"

            if r["quality_type"] == "Rechazo":
                finscan = "Mantener rechazo al final del bloque de completación"
            elif r["grade"] != "-":
                finscan = f"Override temporal a grado {r['grade']} para cierre de largo"
            else:
                finscan = "Sin override de grado"

            restore = "Restaurar grado original al cerrar este objetivo"
            drymill = "Desactivar largo en Drymill cuando alcance cierre"

            plan_lines.append({
                "priority": idx,
                "bin_id": r["bin_id"],
                "grade": r["grade"],
                "quality_type": r["quality_type"],
                "length_mm": r.get("length_mm"),
                "fill_percentage": r["fill_percentage"],
                "pieces": r["pieces"],
                "action": action,
                "finscan_action": finscan,
                "restore_action": restore,
                "drymill_action": drymill,
                "product_name": r["product_name"],
            })

        if stacker2_snapshot is None:
            stacker2_data = {
                "bin_id": 33,
                "status": "Sin datos",
                "action": "Validar Stacker 2 con operador antes de corte",
            }
        else:
            s_fill = stacker2_snapshot["fill_percentage"]
            s_pieces = stacker2_snapshot["pieces"]
            if s_pieces <= 0:
                s_action = "Sin paquete activo en Stacker 2"
            elif s_fill >= 100:
                s_action = "Completar evacuación/cierre del paquete en Stacker 2"
            else:
                s_action = "Completar primero paquete en Stacker 2 y confirmar madera en mesa"

            stacker2_data = {
                "bin_id": 33,
                "fill_percentage": s_fill,
                "pieces": s_pieces,
                "status": stacker2_snapshot["status"],
                "action": s_action,
            }

        steps = [
            "Completar paquete en Stacker 2 antes del corte de programa.",
            "Consultar disponibilidad real de madera en mesa con operador de Stacker.",
            "Si no alcanza madera, ejecutar cierre aproximado para evitar saldos.",
            "Trabajar con 3 a 4 líneas simultáneas para cierre ordenado.",
            "Priorizar calidad/grado principal y avanzar hacia rechazo.",
            "Completar largos de mayor a menor y desactivar largos completados en Drymill.",
            "Restaurar asignación original de grado en FinScan al finalizar.",
        ]
        if quiet_window:
            steps.insert(0, "Fuera de ventana activa (17:30-00:00): usar este plan como preparación, no ejecución en línea.")

        rules = {
            "line_window": f"{safe_lines} líneas sugeridas",
            "grade_order": "Principal -> COL -> Rechazo",
            "length_order": "Mayor a menor",
            "stacker2_first": True,
        }

        return json_response({
            "generated_at": runtime_now.isoformat(),
            "max_lines": safe_lines,
            "runtime": {
                "quiet_window": quiet_window,
                "quiet_window_label": "17:30-00:00",
                "line_expected_active": not quiet_window,
            },
            "rules": rules,
            "stacker2": stacker2_data,
            "lines": plan_lines,
            "steps": steps,
        })
    except Exception as e:
        import traceback
        print(f"[API ERROR] /api/corte-programa/plan: {traceback.format_exc()}")
        return JSONResponse(status_code=500, content={"error": str(e)})

# --- Shift Intelligence API ---

@app.get("/api/turns")
def get_turns(limit: int = 15):
    """List recent shifts from MongoDB."""
    if db is None:
        return []

    safe_limit = max(1, min(limit, 100))
    turns = []
    # Avoid errors if table is empty
    cursor = db.turns.find().sort("_id", -1).limit(safe_limit)
    for t in cursor:
        t['_id'] = str(t['_id'])
        # Formatear fechas
        for key in ['start', 'end']:
            if isinstance(t.get(key), datetime):
                t[key] = t[key].isoformat()
        turns.append(t)
    return turns

@app.get("/api/turns/{turn_id}/summary")
def get_turn_summary(turn_id: str):
    """Calculate Arauco-style Shift KPIs."""
    try:
        if db is None:
            return JSONResponse(status_code=503, content={"error": "Database unavailable"})

        # Check if turn_id is valid
        if not turn_id:
            return JSONResponse(status_code=400, content={"error": "Invalid Turn ID format"})

        try:
            turn_oid = ObjectId(turn_id)
        except InvalidId:
            return JSONResponse(status_code=400, content={"error": "Invalid Turn ID format"})

        turn = db.turns.find_one({"_id": turn_oid})
        if not turn:
            return JSONResponse(status_code=404, content={"error": "Turn not found"})
        
        start_dt = turn.get('start')
        if not isinstance(start_dt, datetime):
            return JSONResponse(status_code=500, content={"error": "Turn has invalid start date"})

        end_dt = turn.get('end') or datetime.now()
        
        # 1. Fetch all items in this turn
        query = {"created_at": {"$gte": start_dt, "$lte": end_dt}}
        pieces = list(db.datalogger_products.find(query))
        
        # 2. Basic Metrics
        total_pzas = len(pieces)
        rejects_pzas = len([p for p in pieces if p.get('reject') is True])
        duration_min = max(1, (end_dt - start_dt).total_seconds() / 60)
        
        # 3. Volume Calculation (m3)
        update_product_catalog()
        vol_prod = 0.0
        for p in pieces:
            if not p.get('reject'):
                p_obj = p.get('product') or {}
                prod_meta = product_catalog.get(str(p.get('product_id')), {})

                w = (
                    p_obj.get('width_nominal')
                    or safe_float((p_obj.get('width') or {}).get('nominal'))
                    or prod_meta.get('width_nominal')
                    or safe_float((prod_meta.get('width') or {}).get('nominal'))
                )
                t = (
                    p_obj.get('thickness_nominal')
                    or safe_float((p_obj.get('thickness') or {}).get('nominal'))
                    or prod_meta.get('thickness_nominal')
                    or safe_float((prod_meta.get('thickness') or {}).get('nominal'))
                )
                l = extract_length(p)
                vol_prod += (safe_float(w) * safe_float(t) * safe_float(l)) / 1000000000.0

        # 4. Indicators
        ppm = total_pzas / duration_min
        yield_rate = ((total_pzas - rejects_pzas) / total_pzas * 100) if total_pzas > 0 else 0
        accepted_pzas = max(0, total_pzas - rejects_pzas)
        staker2_pzas = len([
            p for p in pieces
            if (p.get('reject') is not True) and (safe_float(p.get('bin_id')) == 33)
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
        import traceback
        print(f"[API ERROR] {traceback.format_exc()}")
        return JSONResponse(status_code=500, content={"error": str(e)})
# --- Cascading Trim Logic API (Fase 2) ---

@app.get("/api/cascade/matrix")
def get_cascade_matrix():
    """Retorna el estado de los buzones ordenados por Grado y Largo para la vista de Cascada."""
    # En producción esto calcularía agregaciones sobre la matriz activa de Tisa
    return {
       "grades": ["Grado 1", "Grado 2", "Grado 3", "Económico"],
       "lengths": [4270, 3960, 3660, 3350, 3050],
       "status": {
          "Grado 1_4270": {"fill": 100, "bin": "1"},
          "Grado 1_3960": {"fill": 85, "bin": "2"},
          "Grado 1_3660": {"fill": 40, "bin": "3"},
          "Grado 1_3350": {"fill": 10, "bin": "4"},
          "Grado 1_3050": {"fill": 5, "bin": "5"},
          "Grado 2_4270": {"fill": 60, "bin": "6"},
          "Grado 2_3960": {"fill": 90, "bin": "7"},
          "Grado 2_3660": {"fill": 20, "bin": "8"},
          "Grado 2_3350": {"fill": 0, "bin": "9"},
          "Grado 2_3050": {"fill": 0, "bin": "10"},
          "Grado 3_4270": {"fill": 100, "bin": "11"},
          "Grado 3_3960": {"fill": 100, "bin": "12"},
          "Grado 3_3660": {"fill": 95, "bin": "13"},
          "Grado 3_3350": {"fill": 30, "bin": "14"},
          "Grado 3_3050": {"fill": 10, "bin": "15"}
       }
    }

from pydantic import BaseModel
class CascadeRequest(BaseModel):
    source_grade: str
    source_length: int
    target_grade: str
    target_length: int

@app.post("/api/cascade/trigger")
def trigger_cascade(req: CascadeRequest):
    """Recibe la orden del WebApp y actualiza la regla de Tisa en MongoDB o envía un STOMP."""
    # Aquí es donde inyectamos la lógica 'Opción 2' de integración a Tisa
    try:
        print(f"[TISA INTEGRATION] Activando Cascada: {req.source_grade} L={req.source_length} -> {req.target_grade} L={req.target_length}")
        # Simulamos la latencia de actualizar la colección 'sorts' o 'trim_rules' en Mongo:
        # db.sorts.update_many({"grade": req.source_grade, "length": req.source_length}, {"$set": {"downgrade_to": ...}})
        return {"status": "success", "message": f"Regla de corte actualizada. Trim Saw despuntará sobrante a {req.target_length}mm."}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


# ============================================================
# MÓDULO: Velocidad de línea por turno (buckets temporales)
# ============================================================

@app.get("/api/speed/shift-series")
def get_speed_shift_series(bucket_minutes: int = 10, fecha: str = None):
    """
    Retorna la velocidad real vs potencial dividida en buckets de tiempo para el turno indicado.
    - bucket_minutes: 1 | 10 | 30 | 60
    - fecha: YYYY-MM-DD (omitir = hoy)
    """
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        return JSONResponse(
            status_code=400,
            content={"error": f"bucket_minutes debe ser uno de {sorted(VALID)}"},
        )
    if fecha is not None:
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "fecha debe tener formato YYYY-MM-DD"})

    try:
        result = compute_speed_buckets_for_shift(bucket_minutes, fecha)
        return {
            "status": "ok",
            "bucket_minutes": bucket_minutes,
            **result,
        }
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "error": str(e),
                "bucket_minutes": bucket_minutes,
                "shift": {},
                "summary": {
                    "real_lpm_avg": 0,
                    "potential_lpm_avg": 0,
                    "cumplimiento_percent": 0,
                    "pieces_total": 0,
                    "expected_total": 0,
                },
                "items": [],
                "degraded_mode": True,
            },
        )


@app.get("/api/speed/shift-series/export")
def export_speed_shift_series(bucket_minutes: int = 10, fecha: str = None, format: str = "csv"):
    """
    Descarga los buckets de velocidad como CSV o JSON.
    - format: csv | json
    """
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        return JSONResponse(status_code=400, content={"error": f"bucket_minutes debe ser uno de {sorted(VALID)}"})

    try:
        result = compute_speed_buckets_for_shift(bucket_minutes, fecha)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

    items = result.get("items") or []
    date_tag = fecha or datetime.now().strftime("%Y-%m-%d")

    if format == "json":
        import io as _io
        content = json.dumps({"status": "ok", "bucket_minutes": bucket_minutes, **result}, ensure_ascii=False, indent=2)
        return StreamingResponse(
            iter([content]),
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename=velocidad_turno_{date_tag}_{bucket_minutes}min.json"},
        )

    # CSV
    import io as _io
    import csv as _csv
    buf = _io.StringIO()
    writer = _csv.writer(buf)
    writer.writerow([
        "bucket_start", "bucket_end", "label",
        "program_id", "program_name",
        "escuadria_cepilladora", "escuadria_sorter",
        "real_lpm", "potential_lpm", "cumplimiento_percent",
        "pieces_count", "expected_pieces",
    ])
    for row in items:
        writer.writerow([
            row.get("bucket_start", ""),
            row.get("bucket_end", ""),
            row.get("label", ""),
            row.get("program_id", "") or "",
            row.get("program_name", "") or "",
            row.get("escuadria_cepilladora", "") or "",
            row.get("escuadria_sorter", "") or "",
            row.get("real_lpm", 0),
            row.get("potential_lpm", 0),
            row.get("cumplimiento_percent", 0),
            row.get("pieces_count", 0),
            row.get("expected_pieces", 0),
        ])
    csv_content = "\ufeff" + buf.getvalue()  # BOM para Excel
    filename = f"velocidad_turno_{date_tag}_{bucket_minutes}min.csv"
    return StreamingResponse(
        iter([csv_content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.post("/api/speed/shift-series/archive")
def archive_speed_shift_series(bucket_minutes: int = 10, fecha: str = None):
    """
    Calcula y persiste en SQLite los buckets de velocidad para un turno.
    Permite consultar históricos sin recalcular desde MongoDB.
    """
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        return JSONResponse(status_code=400, content={"error": f"bucket_minutes debe ser uno de {sorted(VALID)}"})

    try:
        result = compute_speed_buckets_for_shift(bucket_minutes, fecha)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

    items = result.get("items") or []
    shift = result.get("shift") or {}
    date_tag = fecha or datetime.now().strftime("%Y-%m-%d")
    shift_name = shift.get("name") or "Turno"
    shift_signature = f"{date_tag}_{shift_name.replace(' ', '_')}_{bucket_minutes}min"
    now_iso = datetime.now().isoformat()

    init_speed_history_db()
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    try:
        # Eliminar registros anteriores con la misma firma para re-archivar.
        conn.execute(
            "DELETE FROM speed_bucket_history WHERE shift_signature = ? AND bucket_minutes = ?",
            (shift_signature, bucket_minutes),
        )
        for item in items:
            conn.execute(
                """
                INSERT INTO speed_bucket_history (
                    shift_signature, shift_date, shift_name, bucket_minutes,
                    bucket_start, bucket_end,
                    program_id, program_name, escuadria_cepilladora, escuadria_sorter,
                    real_lpm, potential_lpm, cumplimiento_percent,
                    pieces_count, expected_pieces, created_at, payload_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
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
                    now_iso,
                    json.dumps(item, ensure_ascii=False),
                ),
            )
        conn.commit()
        return {
            "status": "ok",
            "shift_signature": shift_signature,
            "archived_buckets": len(items),
        }
    finally:
        conn.close()


# --- Statics ---
# Mount frontend folder
FRONTEND_DIR = os.path.join(RESOURCE_ROOT, "src", "frontend")
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")

if __name__ == "__main__":
    api_host = normalize_api_host(os.getenv("API_HOST", "0.0.0.0"))
    api_port = env_int("API_PORT", 8000, 1, 65535)
    uvicorn.run(app, host=api_host, port=api_port)
