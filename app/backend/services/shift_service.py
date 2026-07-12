import os
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional, Tuple
import repositories.json_config_repository as json_repo
import repositories.sqlite_repository as sqlite_repo
import repositories.shift_instance_repository as shift_inst_repo
from core.logging import shift_logger
from core.config import SHIFT_CONFIG_FILE, STAFF_CONFIG_FILE, SHIFT_PRESETS_FILE

def parse_hhmm_or_none(value: str) -> Optional[datetime]:
    try:
        if not isinstance(value, str):
            return None
        return datetime.strptime(value, "%H:%M")
    except (TypeError, ValueError):
        return None

def parse_iso_or_none(value: str) -> Optional[datetime]:
    try:
        if not value:
            return None
        val = str(value).strip().replace("Z", "+00:00")
        return datetime.fromisoformat(val)
    except Exception:
        return None


def hhmm_to_minutes(value: str) -> Optional[int]:
    dt = parse_hhmm_or_none(value)
    if dt is None:
        return None
    return dt.hour * 60 + dt.minute

def _split_interval_minutes(start_min: int, end_min: int) -> List[Tuple[int, int]]:
    """Splits an interval like 20:00 to 08:00 (which wraps day boundaries)."""
    if start_min < end_min:
        return [(start_min, end_min)]
    # Wraps around midnight
    return [(start_min, 1440), (0, end_min)]

def _intervals_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    intervals_a = _split_interval_minutes(a_start, a_end)
    intervals_b = _split_interval_minutes(b_start, b_end)
    for sa, ea in intervals_a:
        for sb, eb in intervals_b:
            if max(sa, sb) < min(ea, eb):
                return True
    return False

def is_time_within_shift(time_min: int, start_min: int, end_min: int) -> bool:
    if start_min == end_min:
        return True
    if start_min < end_min:
        return start_min <= time_min <= end_min
    else:
        return time_min >= start_min or time_min <= end_min

def is_interval_within_shift(seg_start_min: int, seg_end_min: int, shift_start_min: int, shift_end_min: int) -> bool:
    if shift_start_min == shift_end_min:
        return True
    
    # Split both
    shift_intervals = _split_interval_minutes(shift_start_min, shift_end_min)
    seg_intervals = _split_interval_minutes(seg_start_min, seg_end_min)
    
    # Every segment interval must be fully inside at least one shift interval
    for ss, se in seg_intervals:
        contained = False
        for sh_s, sh_e in shift_intervals:
            if sh_s <= ss and se <= sh_e:
                contained = True
                break
        if not contained:
            return False
    return True

def get_shift_metadata(now: datetime) -> Dict[str, Any]:
    info = get_shift_info(now)
    shift_start = info["start"]
    shift_end = info["end"]
    shift_date = shift_start.strftime("%Y-%m-%d")
    shift_name = info["name"]
    shift_signature = f"{shift_date}_{shift_name.replace(' ', '_')}_{shift_start.strftime('%H%M')}_{shift_end.strftime('%H%M')}"
    return {
        "shift_signature": shift_signature,
        "shift_date": shift_date,
        "shift_name": shift_name,
    }

def _minutes_between_hhmm(start_hhmm: str, end_hhmm: str, colacion_minutes: int = 30) -> int:
    s = hhmm_to_minutes(start_hhmm)
    e = hhmm_to_minutes(end_hhmm)
    if s is None or e is None:
        return 0
    if e <= s:
        e += 1440
    total = max(0, e - s - int(colacion_minutes or 0))
    return int(total)

def get_shift_presets() -> Dict[str, Any]:
    default_presets = {
        "Turno 1": {
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "line_fill_green_percent": 95.0,
            "line_fill_amber_percent": 80.0,
        },
        "Turno 2": {
            "inicio": "20:00",
            "termino": "08:00",
            "colacion": "01:00",
            "line_fill_green_percent": 95.0,
            "line_fill_amber_percent": 80.0,
        },
        "Turno Especial": {
            "inicio": "08:00",
            "termino": "17:30",
            "colacion": "12:15",
            "line_fill_green_percent": 95.0,
            "line_fill_amber_percent": 80.0,
        },
    }
    raw = json_repo.load_shift_presets_raw()
    if not raw:
        return default_presets
        
    presets = dict(default_presets)
    for name, data in raw.items():
        if not isinstance(name, str) or not isinstance(data, dict):
            continue
        inicio = str(data.get("inicio", "")).strip()
        termino = str(data.get("termino", "")).strip()
        colacion = str(data.get("colacion", "")).strip()
        if parse_hhmm_or_none(inicio) is None:
            continue
        if parse_hhmm_or_none(termino) is None:
            continue
        if parse_hhmm_or_none(colacion) is None:
            continue
        
        green = data.get("line_fill_green_percent", presets.get(name, {}).get("line_fill_green_percent", 95.0))
        amber = data.get("line_fill_amber_percent", presets.get(name, {}).get("line_fill_amber_percent", 80.0))
        try:
            green = float(green)
            amber = float(amber)
        except (TypeError, ValueError):
            green, amber = 95.0, 80.0
            
        if green <= 0 or green > 200:
            green = 95.0
        if amber < 0 or amber >= green:
            amber = 80.0
            
        presets[name] = {
            "inicio": inicio,
            "termino": termino,
            "colacion": colacion,
            "line_fill_green_percent": green,
            "line_fill_amber_percent": amber,
        }
    return presets

def save_shift_presets(presets_data: Dict[str, Any]) -> None:
    json_repo.save_shift_presets(presets_data)
    shift_logger.info("Saved shift presets configuration successfully.")

def get_shift_info(now: datetime) -> Dict[str, Any]:
    active_instance = shift_inst_repo.get_active_shift_instance()
    if active_instance:
        config = {
            "nombre": active_instance.get("nombre") or "Turno 1",
            "inicio": active_instance.get("inicio") or "08:00",
            "termino": active_instance.get("termino") or "20:00",
            "colacion": active_instance.get("colacion") or "13:00",
            "line_fill_green_percent": active_instance.get("line_fill_green_percent", 95),
            "line_fill_amber_percent": active_instance.get("line_fill_amber_percent", 80),
        }
    else:
        config = {
            "nombre": "Turno 1",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "line_fill_green_percent": 95,
            "line_fill_amber_percent": 80,
        }
        loaded = json_repo.load_shift_config()
        if loaded:
            config.update(loaded)
        
    try:
        presets = get_shift_presets()
        p = presets.get(str(config.get("nombre", "")).strip()) or {}
        if "line_fill_green_percent" not in config:
            config["line_fill_green_percent"] = p.get("line_fill_green_percent", 95)
        if "line_fill_amber_percent" not in config:
            config["line_fill_amber_percent"] = p.get("line_fill_amber_percent", 80)
    except Exception as e:
        shift_logger.error(f"Error checking presets in get_shift_info: {e}")
        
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
    
    if shift_end <= shift_start:
        if now < shift_end:
            shift_start -= timedelta(days=1)
        else:
            shift_end += timedelta(days=1)
            
    if colacion_start < shift_start:
        colacion_start += timedelta(days=1)
        
    colacion_end = colacion_start + timedelta(minutes=30)
    
    scheduled_minutes = max(0.0, (shift_end - shift_start).total_seconds() / 60.0)
    planned_effective_minutes = max(0.0, scheduled_minutes - 30.0)
    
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

def get_staff_config() -> Dict[str, Any]:
    return json_repo.load_staff_config()

def add_staff_member(member_type: str, name: str) -> None:
    config = json_repo.load_staff_config()
    key = "supervisores" if member_type == "supervisor" else "operadores"
    members = config.setdefault(key, [])
    if name.strip() and name.strip() not in members:
        members.append(name.strip())
    json_repo.save_staff_config(config)
    shift_logger.info(f"Added new staff member: {name} ({member_type})")

def remove_staff_member(member_type: str, name: str) -> None:
    config = json_repo.load_staff_config()
    key = "supervisores" if member_type == "supervisor" else "operadores"
    members = config.get(key, [])
    if name.strip() in members:
        members.remove(name.strip())
    json_repo.save_staff_config(config)
    shift_logger.info(f"Removed staff member: {name} ({member_type})")

def update_staff_member(member_type: str, old_name: str, new_name: str) -> None:
    config = json_repo.load_staff_config()
    key = "supervisores" if member_type == "supervisor" else "operadores"
    members = config.get(key, [])
    if old_name.strip() in members:
        idx = members.index(old_name.strip())
        members[idx] = new_name.strip()
    json_repo.save_staff_config(config)
    shift_logger.info(f"Updated staff member: {old_name} -> {new_name} ({member_type})")

def get_shift_history(limit: int = 50) -> List[Dict[str, Any]]:
    return sqlite_repo.get_indicadores_shift_history(limit)

def get_latest_shift_history(shift_signature: Optional[str] = None) -> Optional[Dict[str, Any]]:
    payload_dict = sqlite_repo.get_latest_indicadores_shift_history(shift_signature)
    if payload_dict and payload_dict.get("payload_json"):
        return json.loads(payload_dict["payload_json"])
    return None

def is_operations_quiet_window(now: datetime = None) -> bool:
    dt = now or datetime.now()
    minutes = dt.hour * 60 + dt.minute
    return (17 * 60 + 30) <= minutes < (24 * 60)

def archive_shift_indicators(payload: dict) -> dict:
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
            except:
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
        "summary_cache": payload.get("summary_cache"),
        "bins_cache": payload.get("bins_cache"),
        "trim_loss_cache": payload.get("trim_loss_cache"),
        "cache_status": payload.get("cache_status") or "missing",
    }
    
    shift_logger.info(f"Archiving shift indicators payload. Signature: {shift_signature}")
    history_id = sqlite_repo.insert_indicadores_shift(
        shift_signature=shift_signature,
        shift_date=str(shift.get("fecha") or ""),
        shift_name=str(shift.get("nombre") or ""),
        shift_start=str(shift.get("inicio") or ""),
        shift_end=str(shift.get("termino") or ""),
        colacion=str(shift.get("colacion") or ""),
        supervisor=str(shift.get("supervisor") or ""),
        operador=str(shift.get("operador") or ""),
        total_programs=len({str((row or {}).get("programId") or "") for row in rows if isinstance(row, dict)}),
        total_rows=len(rows),
        total_pieces=total_pieces,
        archived_at=safe_payload["archivedAt"],
        source=safe_payload["source"],
        payload_json=json.dumps(safe_payload, ensure_ascii=False),
        shift_instance_id=payload.get("shift_instance_id"),
    )
    
    return {
        "status": "ok",
        "history_id": history_id,
        "total_rows": len(rows),
        "total_pieces": total_pieces,
    }
