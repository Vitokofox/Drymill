from datetime import datetime
import json
from typing import List, Dict, Any, Optional
import repositories.production_program_repository as program_repo
import repositories.shift_instance_repository as shift_repo
import services.shift_service as legacy_shift_srv
import repositories.json_config_repository as json_repo
from core.logging import shift_logger
from core.sqlite import get_sqlite_conn

def hhmm_to_relative_minutes(hhmm_str: str, sh_start_min: int) -> int:
    val_min = legacy_shift_srv.hhmm_to_minutes(hhmm_str)
    if val_min is None:
        return 0
    rel = val_min - sh_start_min
    if rel < 0:
        rel += 1440
    return rel

def relative_minutes_to_hhmm(rel_min: int, sh_start_min: int) -> str:
    total_min = (sh_start_min + rel_min) % 1440
    h = total_min // 60
    m = total_min % 60
    return f"{h:02d}:{m:02d}"

def sort_segments_by_shift(segments: List[Dict[str, Any]], shift: Dict[str, Any]) -> List[Dict[str, Any]]:
    sh_start = legacy_shift_srv.hhmm_to_minutes(shift["inicio"])
    if sh_start is None:
        return segments
    def get_rel_start(seg: Dict[str, Any]) -> int:
        return hhmm_to_relative_minutes(seg.get("inicio", "00:00"), sh_start)
    return sorted(segments, key=get_rel_start)

def _now_iso() -> str:
    return datetime.now().isoformat()

def _adjust_active_segment_to_now(segments: List[Dict[str, Any]], shift: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not segments or not shift:
        return segments
    if shift.get("status") != "ACTIVE":
        return segments

    # Get current local time
    now_dt = datetime.now()
    now_hhmm = now_dt.strftime("%H:%M")
    
    sh_start_min = legacy_shift_srv.hhmm_to_minutes(shift["inicio"])
    if sh_start_min is None:
        return segments
        
    now_rel = hhmm_to_relative_minutes(now_hhmm, sh_start_min)
    
    # Find the active segment: the last one whose start time is <= now_rel
    active_idx = -1
    for idx, seg in enumerate(segments):
        s_rel = hhmm_to_relative_minutes(seg.get("inicio", "00:00"), sh_start_min)
        if s_rel <= now_rel:
            active_idx = idx
            
    if active_idx != -1:
        new_segments = []
        for idx, seg in enumerate(segments):
            if idx == active_idx:
                cloned = dict(seg)
                cloned["termino"] = now_hhmm
                new_segments.append(cloned)
            else:
                new_segments.append(seg)
        return new_segments
        
    return segments

def get_current_program() -> Optional[Dict[str, Any]]:
    shift = shift_repo.get_active_shift_instance() or shift_repo.get_latest_open_shift_instance()
    if not shift:
        return None
    prog = program_repo.get_active_program_for_shift(int(shift["id"])) or program_repo.get_latest_program_any_status(int(shift["id"]))
    if not prog:
        return None
    items = program_repo.get_program_segments(int(prog["id"]))
    items = sort_segments_by_shift(items, shift)
    items = _adjust_active_segment_to_now(items, shift)
    return {
        "shift_instance": shift,
        "program": prog,
        "items": items,
    }

def save_program_segments(shift_instance_id: int, segments: List[Dict[str, Any]]) -> Dict[str, Any]:
    shift_logger.info(f"[Turnos MES Debug] Guardando programa para turno ID {shift_instance_id}")
    
    # 1. Validate active/draft shift
    shift = shift_repo.get_shift_instance_by_id(shift_instance_id)
    if not shift:
        raise ValueError(f"No se encontró el turno con ID {shift_instance_id}")
    if shift["status"] not in {"ACTIVE", "DRAFT"}:
        raise ValueError(f"El turno asociado no está activo (Estado actual: {shift['status']}).")
        
    sh_start = legacy_shift_srv.hhmm_to_minutes(shift["inicio"])
    sh_end = legacy_shift_srv.hhmm_to_minutes(shift["termino"])
    if sh_start is None or sh_end is None:
        raise ValueError("Horario de inicio/término del turno vigente no es válido.")

    shift_duration = sh_end - sh_start
    if shift_duration <= 0:
        shift_duration += 1440

    # 2. Validate segments
    if not segments:
        raise ValueError("Debe agregar al menos un programa de consumo para guardar.")

    # Sort incoming segments operationally relative to shift start
    def get_incoming_rel_start(seg: Dict[str, Any]) -> int:
        return hhmm_to_relative_minutes(seg.get("inicio", "00:00"), sh_start)
    segments = sorted(segments, key=get_incoming_rel_start)
        
    tramos_rel = []
    for idx, item in enumerate(segments):
        nombre = f"Programa {idx + 1}"
        inicio = str(item.get("inicio") or "").strip()
        termino = str(item.get("termino") or "").strip()
        esc_cep = str(item.get("escuadria_cepilladora") or item.get("escuadria_cep") or "").strip().lower().replace(" ", "")
        esc_sort = str(item.get("escuadria_sorter") or "").strip().lower().replace(" ", "")

        if not inicio or not termino:
            raise ValueError(f"Inicio y término son obligatorios en programa '{nombre}'")
        if not esc_cep or not esc_sort:
            raise ValueError(f"Escuadría cepilladora y sorter son obligatorias en programa '{nombre}'")

        s_min = legacy_shift_srv.hhmm_to_minutes(inicio)
        e_min = legacy_shift_srv.hhmm_to_minutes(termino)
        if s_min is None or e_min is None:
            raise ValueError(f"Horario inválido en programa '{nombre}'")

        s_rel = hhmm_to_relative_minutes(inicio, sh_start)
        e_rel = hhmm_to_relative_minutes(termino, sh_start)
        if e_rel < s_rel:
            e_rel += 1440

        try:
            val_id = int(item.get("id")) if item.get("id") is not None else None
        except (ValueError, TypeError):
            val_id = None

        tramos_rel.append({
            "id": val_id,
            "nombre": nombre,
            "escuadria_cepilladora": esc_cep,
            "escuadria_sorter": esc_sort,
            "activo": bool(item.get("activo", True)),
            "s_rel": s_rel,
            "e_rel": e_rel,
            "start_changed": False,
            "end_changed": False
        })
        
    # 3. Retrieve or create program
    now = _now_iso()
    prog = program_repo.get_active_program_for_shift(shift_instance_id)
    if not prog:
        prog_id = program_repo.create_production_program(shift_instance_id, "ACTIVE", '{"cepilladora": 70, "sorter": 30}', now)
        prog = program_repo.get_program_by_id(prog_id)
    else:
        program_repo.update_program_status(prog["id"], "ACTIVE", now)
        prog["status"] = "ACTIVE"
        prog["updated_at"] = now
        
    # 4. Fetch and sort existing segments for change detection
    existing_segments = program_repo.get_program_segments(prog["id"])
    existing_segments = sort_segments_by_shift(existing_segments, shift)
    existing_by_id = {ext["id"]: ext for ext in existing_segments if ext.get("id")}

    for i, tr in enumerate(tramos_rel):
        match = None
        if tr["id"] and tr["id"] in existing_by_id:
            match = existing_by_id[tr["id"]]
        elif i < len(existing_segments):
            match = existing_segments[i]
            
        if match:
            match_s_rel = hhmm_to_relative_minutes(match["inicio"], sh_start)
            match_e_rel = hhmm_to_relative_minutes(match["termino"], sh_start)
            if match_e_rel < match_s_rel:
                match_e_rel += 1440
            
            if tr["s_rel"] != match_s_rel:
                tr["start_changed"] = True
            if tr["e_rel"] != match_e_rel:
                tr["end_changed"] = True

    # Rule 3: The first segment must start exactly at shift start (relative 0)
    tramos_rel[0]["s_rel"] = 0

    # Rule 4, 5, 6: Alignment of adjacent segment boundaries
    for i in range(1, len(tramos_rel)):
        if tramos_rel[i]["start_changed"]:
            tramos_rel[i-1]["e_rel"] = tramos_rel[i]["s_rel"]
        elif tramos_rel[i-1]["end_changed"]:
            tramos_rel[i]["s_rel"] = tramos_rel[i-1]["e_rel"]
        elif tramos_rel[i]["s_rel"] < tramos_rel[i-1]["e_rel"]:
            raise ValueError(f"Traslape de programas entre '{tramos_rel[i-1]['nombre']}' y '{tramos_rel[i]['nombre']}'")
        elif tramos_rel[i]["s_rel"] > tramos_rel[i-1]["e_rel"]:
            # Gap detected, align previous end to current start
            tramos_rel[i-1]["e_rel"] = tramos_rel[i]["s_rel"]

    # Final forward pass to guarantee absolute continuity
    for i in range(1, len(tramos_rel)):
        tramos_rel[i]["s_rel"] = tramos_rel[i-1]["e_rel"]

    # Duration validation
    for tr in tramos_rel:
        if tr["s_rel"] >= tr["e_rel"]:
            raise ValueError(f"El programa '{tr['nombre']}' tiene un horario de inicio igual o posterior al de término.")

    # Rule 7 & 8: Last program end time check against shift end
    last_e_rel = tramos_rel[-1]["e_rel"]
    if last_e_rel > shift_duration:
        end_hhmm = relative_minutes_to_hhmm(last_e_rel, sh_start)
        shift_end_hhmm = shift["termino"]
        raise ValueError(f"No es posible extender el programa hasta las {end_hhmm} porque el turno finaliza a las {shift_end_hhmm}. Primero modifique la hora de término del turno.")

    # Convert relative times back to HH:MM strings
    clean_segments = []
    for tr in tramos_rel:
        start_hhmm = relative_minutes_to_hhmm(tr["s_rel"], sh_start)
        end_hhmm = relative_minutes_to_hhmm(tr["e_rel"], sh_start)
        clean_segments.append({
            "id": tr["id"],
            "nombre": tr["nombre"],
            "inicio": start_hhmm,
            "termino": end_hhmm,
            "escuadria_cepilladora": tr["escuadria_cepilladora"],
            "escuadria_sorter": tr["escuadria_sorter"],
            "activo": tr["activo"]
        })

    # Save segments in SQLite, preserving explicit IDs where available
    with get_sqlite_conn() as conn:
        conn.execute("DELETE FROM production_program_segments WHERE program_id = ?", (prog["id"],))
        for seg in clean_segments:
            if seg.get("id") is not None:
                conn.execute(
                    """
                    INSERT INTO production_program_segments (
                        id, program_id, nombre, inicio, termino, escuadria_cepilladora, escuadria_sorter, activo, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        seg["id"],
                        prog["id"],
                        seg["nombre"],
                        seg["inicio"],
                        seg["termino"],
                        seg["escuadria_cepilladora"],
                        seg["escuadria_sorter"],
                        1 if seg.get("activo", True) else 0,
                        now
                    )
                )
            else:
                conn.execute(
                    """
                    INSERT INTO production_program_segments (
                        program_id, nombre, inicio, termino, escuadria_cepilladora, escuadria_sorter, activo, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        prog["id"],
                        seg["nombre"],
                        seg["inicio"],
                        seg["termino"],
                        seg["escuadria_cepilladora"],
                        seg["escuadria_sorter"],
                        1 if seg.get("activo", True) else 0,
                        now
                    )
                )
        conn.commit()

    # Retrieve final segments with database IDs and sort them operationally
    saved_segments = program_repo.get_program_segments(prog["id"])
    saved_segments = sort_segments_by_shift(saved_segments, shift)
    
    # 5. Audit log
    shift_repo.insert_shift_event(shift_instance_id, "UPDATE_PROGRAM", f"Programa de consumo guardado con {len(saved_segments)} programas.", now)
    
    return {
        "program": prog,
        "items": saved_segments
    }

def activate_program(shift_instance_id: int) -> Dict[str, Any]:
    shift = shift_repo.get_shift_instance_by_id(shift_instance_id)
    if not shift:
        raise ValueError(f"No se encontró el turno con ID {shift_instance_id}")
    if shift["status"] != "ACTIVE":
        raise ValueError("No puede existir programa ACTIVE sin turno ACTIVE.")

    now = _now_iso()
    prog = program_repo.get_active_program_for_shift(shift_instance_id) or program_repo.get_latest_program_any_status(shift_instance_id)
    if not prog:
        prog_id = program_repo.create_production_program(shift_instance_id, "EMPTY", '{"cepilladora": 70, "sorter": 30}', now)
        prog = program_repo.get_program_by_id(prog_id)

    segments = program_repo.get_program_segments(int(prog["id"]))
    segments = sort_segments_by_shift(segments, shift)
    next_status = "ACTIVE" if segments else "EMPTY"
    program_repo.update_program_status(int(prog["id"]), next_status, now)
    shift_repo.insert_shift_event(shift_instance_id, "ACTIVATE_PROGRAM", f"Programa {prog['id']} marcado como {next_status}.", now)
    prog["status"] = next_status
    prog["updated_at"] = now
    return {"program": prog, "items": segments}

def clear_program_segments(shift_instance_id: int) -> Dict[str, Any]:
    shift_logger.info(f"[Turnos MES Debug] Limpiando programa para turno ID {shift_instance_id}")
    
    shift = shift_repo.get_shift_instance_by_id(shift_instance_id)
    if not shift:
        raise ValueError(f"No se encontró el turno con ID {shift_instance_id}")
    if shift["status"] not in {"ACTIVE", "DRAFT"}:
        raise ValueError(f"El turno asociado no está activo (Estado actual: {shift['status']}).")
        
    now = _now_iso()
    prog = program_repo.get_active_program_for_shift(shift_instance_id)
    if prog:
        program_repo.clear_program_segments(prog["id"])
        program_repo.update_program_status(prog["id"], "EMPTY", now)
        prog["status"] = "EMPTY"
        prog["updated_at"] = now
        
        # Audit log
        shift_repo.insert_shift_event(shift_instance_id, "CLEAR_PROGRAM", "Programa de consumo vaciado y marcado como EMPTY.", now)
    else:
        # Create empty program if doesn't exist
        prog_id = program_repo.create_production_program(shift_instance_id, "EMPTY", '{"cepilladora": 70, "sorter": 30}', now)
        prog = program_repo.get_program_by_id(prog_id)
        
    return {
        "program": prog,
        "items": []
    }

def get_active_program_for_shift(shift_instance_id: int) -> Optional[Dict[str, Any]]:
    prog = program_repo.get_active_program_for_shift(shift_instance_id)
    if not prog:
        return None
    shift = shift_repo.get_shift_instance_by_id(shift_instance_id)
    segments = program_repo.get_program_segments(prog["id"])
    if shift:
        segments = sort_segments_by_shift(segments, shift)
        segments = _adjust_active_segment_to_now(segments, shift)
    return {
        "program": prog,
        "items": segments
    }

def sync_program_from_legacy(shift_instance_id: int, raw_program: Dict[str, Any]) -> Dict[str, Any]:
    items = raw_program.get("items") if isinstance(raw_program.get("items"), list) else []
    if not items:
        return clear_program_segments(shift_instance_id)
    return save_program_segments(shift_instance_id, items)

def get_current_program_or_fallback() -> Dict[str, Any]:
    shift = shift_repo.get_latest_open_shift_instance()
    if shift:
        prog = program_repo.get_active_program_for_shift(int(shift["id"])) or program_repo.get_latest_program_any_status(int(shift["id"]))
        if not prog:
            return {
                "version": 1,
                "machine_shares": {"cepilladora": 70, "sorter": 30},
                "items": [],
                "shift_instance_id": int(shift["id"]),
                "production_program_id": None,
                "shift_signature": shift.get("shift_signature"),
                "shift_date": str(shift.get("start_time") or "")[:10] if shift.get("start_time") else datetime.now().strftime("%Y-%m-%d"),
                "shift_name": shift.get("nombre"),
                "updated_at": str(shift.get("created_at")),
                "source": "production_programs"
            }
            
        segments = program_repo.get_program_segments(int(prog["id"]))
        segments = sort_segments_by_shift(segments, shift)
        segments = _adjust_active_segment_to_now(segments, shift)
        
        legacy_items = []
        for seg in segments:
            legacy_items.append({
                "id": seg.get("id"),
                "nombre": seg.get("nombre"),
                "inicio": seg.get("inicio"),
                "termino": seg.get("termino"),
                "escuadria_cepilladora": seg.get("escuadria_cepilladora"),
                "escuadria_sorter": seg.get("escuadria_sorter"),
                "activo": bool(seg.get("activo", True))
            })
            
        try:
            shares = json.loads(prog.get("machine_shares_json") or '{"cepilladora": 70, "sorter": 30}')
        except Exception:
            shares = {"cepilladora": 70, "sorter": 30}
            
        return {
            "version": int(prog.get("version") or 1),
            "machine_shares": shares,
            "items": legacy_items,
            "shift_instance_id": int(shift["id"]),
            "production_program_id": int(prog["id"]),
            "shift_signature": shift.get("shift_signature"),
            "shift_date": str(shift.get("start_time") or "")[:10] if shift.get("start_time") else datetime.now().strftime("%Y-%m-%d"),
            "shift_name": shift.get("nombre"),
            "updated_at": prog.get("updated_at"),
            "source": "production_programs"
        }
        
    legacy_prog = json_repo.load_consumo_program_raw()
    raw_items = legacy_prog.get("items") or []
    legacy_items = []
    for item in raw_items:
        legacy_items.append({
            "id": item.get("id"),
            "nombre": item.get("nombre"),
            "inicio": item.get("inicio"),
            "termino": item.get("termino"),
            "escuadria_cepilladora": item.get("escuadria_cepilladora"),
            "escuadria_sorter": item.get("escuadria_sorter"),
            "activo": bool(item.get("activo", True))
        })
        
    return {
        "version": int(legacy_prog.get("version") or 1),
        "machine_shares": legacy_prog.get("machine_shares") or {"cepilladora": 70, "sorter": 30},
        "items": legacy_items,
        "shift_instance_id": None,
        "production_program_id": None,
        "shift_signature": legacy_prog.get("shift_signature"),
        "shift_date": legacy_prog.get("shift_date"),
        "shift_name": legacy_prog.get("shift_name"),
        "updated_at": legacy_prog.get("updated_at"),
        "source": "json_config"
    }

def get_program_for_shift_or_fallback(shift_instance_id: int) -> Dict[str, Any]:
    shift = shift_repo.get_shift_instance_by_id(shift_instance_id)
    if shift:
        prog = program_repo.get_active_program_for_shift(int(shift["id"])) or program_repo.get_latest_program_any_status(int(shift["id"]))
        if not prog:
            return {
                "version": 1,
                "machine_shares": {"cepilladora": 70, "sorter": 30},
                "items": [],
                "shift_instance_id": int(shift["id"]),
                "production_program_id": None,
                "shift_signature": shift.get("shift_signature"),
                "shift_date": str(shift.get("start_time") or "")[:10] if shift.get("start_time") else datetime.now().strftime("%Y-%m-%d"),
                "shift_name": shift.get("nombre"),
                "updated_at": str(shift.get("created_at")),
                "source": "production_programs"
            }
            
        segments = program_repo.get_program_segments(int(prog["id"]))
        segments = sort_segments_by_shift(segments, shift)
        segments = _adjust_active_segment_to_now(segments, shift)
        
        legacy_items = []
        for seg in segments:
            legacy_items.append({
                "id": seg.get("id"),
                "nombre": seg.get("nombre"),
                "inicio": seg.get("inicio"),
                "termino": seg.get("termino"),
                "escuadria_cepilladora": seg.get("escuadria_cepilladora"),
                "escuadria_sorter": seg.get("escuadria_sorter"),
                "activo": bool(seg.get("activo", True))
            })
            
        try:
            shares = json.loads(prog.get("machine_shares_json") or '{"cepilladora": 70, "sorter": 30}')
        except Exception:
            shares = {"cepilladora": 70, "sorter": 30}
            
        return {
            "version": int(prog.get("version") or 1),
            "machine_shares": shares,
            "items": legacy_items,
            "shift_instance_id": int(shift["id"]),
            "production_program_id": int(prog["id"]),
            "shift_signature": shift.get("shift_signature"),
            "shift_date": str(shift.get("start_time") or "")[:10] if shift.get("start_time") else datetime.now().strftime("%Y-%m-%d"),
            "shift_name": shift.get("nombre"),
            "updated_at": prog.get("updated_at"),
            "source": "production_programs"
        }
        
    legacy_prog = json_repo.load_consumo_program_raw()
    raw_items = legacy_prog.get("items") or []
    legacy_items = []
    for item in raw_items:
        legacy_items.append({
            "id": item.get("id"),
            "nombre": item.get("nombre"),
            "inicio": item.get("inicio"),
            "termino": item.get("termino"),
            "escuadria_cepilladora": item.get("escuadria_cepilladora"),
            "escuadria_sorter": item.get("escuadria_sorter"),
            "activo": bool(item.get("activo", True))
        })
        
    return {
        "version": int(legacy_prog.get("version") or 1),
        "machine_shares": legacy_prog.get("machine_shares") or {"cepilladora": 70, "sorter": 30},
        "items": legacy_items,
        "shift_instance_id": None,
        "production_program_id": None,
        "shift_signature": legacy_prog.get("shift_signature"),
        "shift_date": legacy_prog.get("shift_date"),
        "shift_name": legacy_prog.get("shift_name"),
        "updated_at": legacy_prog.get("updated_at"),
        "source": "json_config"
    }

