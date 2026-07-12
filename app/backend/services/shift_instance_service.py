from datetime import datetime, timezone
import json
from typing import List, Dict, Any, Optional
import repositories.shift_instance_repository as shift_repo
import repositories.production_program_repository as program_repo
import repositories.json_config_repository as json_repo
from core.logging import shift_logger

def _now_iso() -> str:
    return datetime.now().isoformat()

VALID_SHIFT_STATUSES = {"DRAFT", "ACTIVE", "CLOSED", "ARCHIVED"}

def get_active_shift() -> Optional[Dict[str, Any]]:
    return shift_repo.get_active_shift_instance()

def get_current_shift() -> Optional[Dict[str, Any]]:
    return shift_repo.get_latest_open_shift_instance()

def get_shift_history(limit: int = 50) -> List[Dict[str, Any]]:
    return shift_repo.get_shift_instances_history(limit)

def start_shift(nombre: str, inicio: str, termino: str, colacion: str, supervisor: str, operador: str, line_fill_green_percent: float = 95.0, line_fill_amber_percent: float = 80.0, jornada: Optional[str] = None, observaciones_inicio: Optional[str] = None) -> Dict[str, Any]:
    shift_logger.info(f"[Turnos MES Debug] Iniciar turno {nombre} ({inicio}-{termino}) por {supervisor}")
    
    # Rule check: ensure no other shift is ACTIVE
    active = shift_repo.get_active_shift_instance()
    if active:
        raise ValueError(f"Ya existe un turno activo en ejecución: '{active['nombre']}' (ID: {active['id']}). Cierre el turno actual antes de iniciar uno nuevo.")
    
    now = _now_iso()
    # Generate shift signature
    shift_date = datetime.now().strftime("%Y-%m-%d")
    sig_name = nombre.replace(" ", "_")
    sh_start_clean = inicio.replace(":", "")
    sh_end_clean = termino.replace(":", "")
    shift_signature = f"{shift_date}_{sig_name}_{sh_start_clean}_{sh_end_clean}"
    
    payload = {
        "nombre": nombre,
        "inicio": inicio,
        "termino": termino,
        "colacion": colacion,
        "supervisor": supervisor,
        "operador": operador,
        "line_fill_green_percent": line_fill_green_percent,
        "line_fill_amber_percent": line_fill_amber_percent,
        "status": "ACTIVE",
        "start_time": now,
        "end_time": None,
        "created_at": now,
        "updated_at": now,
        "shift_signature": shift_signature,
        "jornada": jornada,
        "observaciones_inicio": observaciones_inicio,
        "observaciones_cierre": None
    }
    
    instance_id = shift_repo.create_shift_instance(payload)
    payload["id"] = instance_id
    
    # Audit log
    shift_repo.insert_shift_event(instance_id, "START", f"Turno iniciado: {nombre} ({inicio} - {termino}) con Supervisor={supervisor}, Operador={operador}", now)
    
    # Automatically create associated production program with EMPTY status
    program_repo.create_production_program(instance_id, "EMPTY", '{"cepilladora": 70, "sorter": 30}', now)
    
    return payload

def update_shift_details(instance_id: int, supervisor: str, operador: str, nombre: Optional[str] = None, inicio: Optional[str] = None, termino: Optional[str] = None, colacion: Optional[str] = None, jornada: Optional[str] = None, observaciones_inicio: Optional[str] = None, observaciones_cierre: Optional[str] = None) -> Dict[str, Any]:
    shift_logger.info(f"[Turnos MES Debug] Actualizando turno ID {instance_id}")
    
    instance = shift_repo.get_shift_instance_by_id(instance_id)
    if not instance:
        raise ValueError(f"No se encontró el turno con ID {instance_id}")
        
    now = _now_iso()
    
    # Update fields
    instance["supervisor"] = supervisor
    instance["operador"] = operador
    if nombre:
        instance["nombre"] = nombre
    if inicio:
        instance["inicio"] = inicio
    if termino:
        instance["termino"] = termino
    if colacion:
        instance["colacion"] = colacion
    if jornada is not None:
        instance["jornada"] = jornada
    if observaciones_inicio is not None:
        instance["observaciones_inicio"] = observaciones_inicio
    if observaciones_cierre is not None:
        instance["observaciones_cierre"] = observaciones_cierre
        
    # Regenerate signature if name or hours changed
    shift_date = instance["start_time"][:10] if instance.get("start_time") else datetime.now().strftime("%Y-%m-%d")
    sig_name = instance["nombre"].replace(" ", "_")
    sh_start_clean = instance["inicio"].replace(":", "")
    sh_end_clean = instance["termino"].replace(":", "")
    instance["shift_signature"] = f"{shift_date}_{sig_name}_{sh_start_clean}_{sh_end_clean}"
    instance["updated_at"] = now
    
    shift_repo.update_shift_instance(instance_id, instance)
    
    # Audit log
    shift_repo.insert_shift_event(instance_id, "UPDATE", f"Turno actualizado: Supervisor={supervisor}, Operador={operador}, Horario={instance['inicio']}-{instance['termino']}", now)
    
    return instance

def sync_shift_config_as_draft(config: Dict[str, Any]) -> Dict[str, Any]:
    now = _now_iso()
    current = shift_repo.get_latest_open_shift_instance()
    if current and current.get("status") in {"ACTIVE", "DRAFT"}:
        current["nombre"] = str(config.get("nombre") or current.get("nombre") or "Turno")
        current["inicio"] = str(config.get("inicio") or current.get("inicio") or "08:00")
        current["termino"] = str(config.get("termino") or current.get("termino") or "20:00")
        current["colacion"] = str(config.get("colacion") or current.get("colacion") or "13:00")
        current["supervisor"] = str(config.get("supervisor") or current.get("supervisor") or "")
        current["operador"] = str(config.get("operador") or current.get("operador") or "")
        current["line_fill_green_percent"] = float(config.get("line_fill_green_percent") or current.get("line_fill_green_percent") or 95.0)
        current["line_fill_amber_percent"] = float(config.get("line_fill_amber_percent") or current.get("line_fill_amber_percent") or 80.0)
        if current.get("status") != "ACTIVE":
            current["status"] = "DRAFT"
        current["updated_at"] = now
        shift_repo.update_shift_instance(int(current["id"]), current)
        shift_repo.insert_shift_event(int(current["id"]), "SYNC_SHIFT_CONFIG", "Sincronización desde /api/config/shift", now)
        return current

    payload = {
        "nombre": str(config.get("nombre") or "Turno 1"),
        "inicio": str(config.get("inicio") or "08:00"),
        "termino": str(config.get("termino") or "20:00"),
        "colacion": str(config.get("colacion") or "13:00"),
        "supervisor": str(config.get("supervisor") or ""),
        "operador": str(config.get("operador") or ""),
        "line_fill_green_percent": float(config.get("line_fill_green_percent") or 95.0),
        "line_fill_amber_percent": float(config.get("line_fill_amber_percent") or 80.0),
        "status": "DRAFT",
        "start_time": None,
        "end_time": None,
        "created_at": now,
        "updated_at": now,
        "shift_signature": None,
    }
    instance_id = shift_repo.create_shift_instance(payload)
    payload["id"] = instance_id
    shift_repo.insert_shift_event(instance_id, "SYNC_SHIFT_CONFIG", "Borrador creado desde /api/config/shift", now)
    return payload

def get_shift_close_preview(instance_id: int) -> Dict[str, Any]:
    shift_logger.info(f"[Turnos MES Debug] Generando preview de cierre para turno ID {instance_id}")
    
    instance = shift_repo.get_shift_instance_by_id(instance_id)
    if not instance:
        raise ValueError(f"No se encontró el turno con ID {instance_id}")
        
    # Get stats for today/active shift
    import services.shift_service as legacy_shift_srv
    import services.kpi_service as kpi_srv
    from datetime import datetime
    
    # Load today statistics using the legacy stats service
    stats = {}
    try:
        # Simulate stats fetch
        from routers.turnos import _resolve_shift_window_for_fecha
        window = _resolve_shift_window_for_fecha()
        
        # Build kpi calculations
        kpis = kpi_srv.compute_consumo_program_kpis_for_day(datetime.now())
        stats["kpis"] = kpis
    except Exception as e:
        shift_logger.error(f"Error compiling shift kpis in close preview: {e}")
        stats["kpis"] = {"rows": [], "global": {}}
        
    # Load active program segments
    prog = program_repo.get_active_program_for_shift(instance_id)
    segments = []
    if prog:
        segments = program_repo.get_program_segments(prog["id"])
        
    # Warnings
    warnings = []
    if not segments:
        warnings.append("El turno no tiene tramos de programa de consumo configurados.")
    if instance["status"] != "ACTIVE":
        warnings.append(f"El turno no se encuentra en estado ACTIVE (Estado actual: {instance['status']}).")
        
    return {
        "shift": instance,
        "program": prog,
        "segments": segments,
        "kpis": stats.get("kpis"),
        "warnings": warnings
    }

def close_active_shift(instance_id: int, observaciones_cierre: Optional[str] = None) -> Dict[str, Any]:
    shift_logger.info(f"[Turnos MES Debug] Cerrando turno ID {instance_id}")
    
    instance = shift_repo.get_shift_instance_by_id(instance_id)
    if not instance:
        raise ValueError(f"No se encontró el turno con ID {instance_id}")
    if instance["status"] != "ACTIVE":
        raise ValueError(f"El turno no está en ejecución (Estado actual: {instance['status']})")
        
    now = _now_iso()
    
    # Close program
    program_repo.deactivate_all_programs_for_shift(instance_id, now)
    
    # Close shift instance
    shift_repo.close_shift_instance(instance_id, now, "CLOSED", observaciones_cierre)
    shift_repo.insert_shift_event(instance_id, "CLOSE", "Turno cerrado por el supervisor.", now)
    
    # Update local dictionary state
    instance["observaciones_cierre"] = observaciones_cierre
    instance["status"] = "CLOSED"
    instance["end_time"] = now
    
    # Trigger indicators archive
    try:
        import services.shift_service as legacy_shift_srv
        import services.kpi_service as kpi_srv
        from datetime import datetime
        import repositories.mongo_repository as mongo_repo
        
        # Compile final stats payload
        kpis = kpi_srv.compute_consumo_program_kpis_for_day(datetime.now())
        
        # Resolve window details
        from routers.turnos import _resolve_shift_window_for_fecha
        window = _resolve_shift_window_for_fecha()
        
        # Build caches if MongoDB is online
        summary_cache = {}
        bins_cache = {}
        trim_loss_cache = {}
        cache_status = "missing"
        
        if mongo_repo.is_db_available() and not mongo_repo.get_demo_mode():
            try:
                import services.report_service as report_srv_local
                import services.bin_service as bin_srv_local
                
                start_iso = instance["start_time"]
                end_iso = now
                
                summary_cache = report_srv_local.get_period_summary(start_iso, end_iso)
                bins_cache = bin_srv_local.get_bins_summary(start_iso, end_iso)
                trim_loss_cache = report_srv_local.calculate_trim_loss_for_period(start_iso, end_iso)
                
                if (summary_cache and "error" not in summary_cache and summary_cache.get("status") != "degraded" and
                    bins_cache and "error" not in bins_cache and
                    trim_loss_cache and "error" not in trim_loss_cache and trim_loss_cache.get("status") != "degraded"):
                    cache_status = "complete"
                else:
                    cache_status = "partial"
            except Exception as ex:
                shift_logger.error(f"Failed to pre-calculate reports cache during close: {ex}", exc_info=True)
                cache_status = "partial"
        else:
            cache_status = "missing"

        # Mock rows for history format
        # In a real environment we would query the actual Mongo counts or sqlite speed history, 
        # but calling archive_shift_indicators with this payload writes to SQLite database history.
        archive_payload = {
            "shiftSignature": instance["shift_signature"],
            "shift": {
                "fecha": instance.get("jornada") or instance["start_time"][:10],
                "jornada": instance.get("jornada"),
                "nombre": instance["nombre"],
                "inicio": instance["inicio"],
                "termino": instance["termino"],
                "colacion": instance["colacion"],
                "supervisor": instance["supervisor"],
                "operador": instance["operador"],
                "observaciones_inicio": instance.get("observaciones_inicio"),
                "observaciones_cierre": instance.get("observaciones_cierre")
            },
            "rows": kpis.get("rows") or [],
            "activeProgram": program_repo.get_active_program_for_shift(instance_id),
            "source": "mes_close_flow",
            "summary_cache": summary_cache,
            "bins_cache": bins_cache,
            "trim_loss_cache": trim_loss_cache,
            "cache_status": cache_status,
            "shift_instance_id": instance_id
        }
        
        archive_res = legacy_shift_srv.archive_shift_indicators(archive_payload)
        shift_logger.info(f"Successfully archived shift indicators on close: {archive_res}")
        
        # Update shift to ARCHIVED since history is stored
        shift_repo.close_shift_instance(instance_id, now, "ARCHIVED", observaciones_cierre)
        instance["status"] = "ARCHIVED"
    except Exception as e:
        shift_logger.error(f"Failed to archive shift indicators on close: {e}", exc_info=True)
        # Leave shift in CLOSED status
        instance["status"] = "CLOSED"
        
    instance["end_time"] = now
    return instance
