import threading
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
import repositories.json_config_repository as json_repo
import industrial.sensors as sensors_ind
import services.shift_service as shift_srv
from core.config import UTC_OFFSET_HOURS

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
    loaded = json_repo.load_shift_config()
    if loaded:
        return loaded
    return {
        "nombre": "Turno 1",
        "inicio": "08:00",
        "termino": "20:00",
        "colacion": "13:00",
        "line_fill_green_percent": 95,
        "line_fill_amber_percent": 80,
    }

def build_offline_default_stats(now: datetime = None) -> dict:
    current = now or datetime.now()
    shift_cfg = load_shift_config_snapshot()
    potential_table = sensors_ind.load_escuadria_potential_table()
    try:
        shift_info = shift_srv.get_shift_info(current)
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

    green = sensors_ind.safe_float(shift_cfg.get("line_fill_green_percent") or 95)
    amber = sensors_ind.safe_float(shift_cfg.get("line_fill_amber_percent") or 80)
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
        "fo_waiting_program": False,
        "fo_potential_minutes_total": 0.0,
        "fo_restriction_lpm_avg": 0.0,
        "fo_restriction_bottleneck_counts": {},
        "fo_restriction_component_means_lpm": {},
        "fo_restricciones_config_file": "fo_restricciones_config.json",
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
        "planned_effective_minutes": sensors_ind.safe_float(shift_info.get("planned_effective_minutes")),
        "timestamp": current.isoformat(),
        "source_offset_hours": UTC_OFFSET_HOURS,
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
    shift_cfg = load_shift_config_snapshot()
    shift_name = shift_cfg.get("nombre") or "Turno Simulado"
    return {
        "count": 0,
        "total_pieces": 0,
        "shift_name": shift_name,
        "shift_start": datetime.now().isoformat(),
        "shift_end": datetime.now().isoformat(),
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

def reset_offline_sim_state() -> None:
    with offline_sim_lock:
        offline_sim_state["stats"] = None
        offline_sim_state["bins_live"] = None
        offline_sim_state["packages_history"] = None
        offline_sim_state["meta"] = {
            "updated_at": datetime.now().isoformat(),
            "pulse_count": 0,
            "recent_pieces": [],
        }
