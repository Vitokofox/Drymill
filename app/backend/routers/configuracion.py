import os
import json
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status, Request, UploadFile, File
from fastapi.responses import JSONResponse
from typing import Dict, Any, List, Optional
import core.config as cfg
from core.security import verify_api_key
from core.logging import logger
import repositories.json_config_repository as json_repo
import repositories.postgres_config_repository as pg_repo
import repositories.sqlite_repository as sqlite_repo
import services.shift_service as shift_srv
import services.shift_instance_service as shift_inst_srv
import services.kpi_service as kpi_srv
import services.speed_service as speed_srv
import services.production_program_service as prod_prog_srv
import industrial.sensors as sensors_ind
from schemas.config_schemas import (
    StaffAddRemoveSchema,
    StaffUpdateSchema,
    ShiftConfigSchema,
    ShiftPresetItemSchema,
    KpiModelSchema,
    ConsumoProgramSchema,
    PostgresSupervisorSchema,
    PostgresOperadorSchema,
    PostgresProductoSchema,
    PostgresEscuadriaSchema,
)

router = APIRouter()

# --- Client API Key (Public/Unprotected for Local Client, but Dev Only) ---
@router.get("/api/config/client-api-key")
def get_client_api_key():
    if not cfg.ALLOW_CLIENT_KEY_ENDPOINT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client API Key endpoint is disabled in production"
        )
    return {"api_key": cfg.API_KEY}

# --- FO Restricciones ---
@router.get("/api/config/fo-restricciones", dependencies=[Depends(verify_api_key)])
def get_fo_restricciones():
    import services.report_service as report_srv
    return report_srv.load_fo_restricciones_config()

# --- Shift Config ---
@router.get("/api/config/shift", dependencies=[Depends(verify_api_key)])
def get_shift_config():
    current = shift_inst_srv.get_current_shift()
    if current:
        return {
            "id": current.get("id"),
            "jornada": "",
            "nombre": current.get("nombre") or "Turno 1",
            "inicio": current.get("inicio") or "08:00",
            "termino": current.get("termino") or "20:00",
            "colacion": current.get("colacion") or "13:00",
            "supervisor": current.get("supervisor") or "",
            "operador": current.get("operador") or "",
            "status": current.get("status") or "DRAFT",
            "shift_instance_id": current.get("id"),
            "line_fill_green_percent": current.get("line_fill_green_percent", 95.0),
            "line_fill_amber_percent": current.get("line_fill_amber_percent", 80.0),
            "source": "shift_instances",
            "updated_at": current.get("updated_at"),
        }
    loaded = json_repo.load_shift_config()
    if loaded:
        loaded["source"] = "json_config"
        return loaded
    return {
        "jornada": "",
        "nombre": "Turno 1",
        "inicio": "08:00",
        "termino": "20:00",
        "colacion": "13:00",
        "supervisor": "",
        "operador": "",
        "line_fill_green_percent": 95.0,
        "line_fill_amber_percent": 80.0,
    }

@router.post("/api/config/shift", dependencies=[Depends(verify_api_key)])
def save_shift_config(config: ShiftConfigSchema):
    try:
        nombre = (config.nombre or "").strip()
        inicio = (config.inicio or "").strip()
        termino = (config.termino or "").strip()
        colacion = (config.colacion or "").strip()
        supervisor = (config.supervisor or "").strip()
        operador = (config.operador or "").strip()

        if not nombre:
            return JSONResponse(status_code=400, content={"error": "El nombre del turno es obligatorio"})
        if not inicio:
            return JSONResponse(status_code=400, content={"error": "La hora de inicio es obligatoria"})
        if not termino:
            return JSONResponse(status_code=400, content={"error": "La hora de término es obligatoria"})
        if not colacion:
            return JSONResponse(status_code=400, content={"error": "La hora de colación es obligatoria"})
        if not supervisor:
            return JSONResponse(status_code=400, content={"error": "El supervisor es obligatorio"})
        if not operador:
            return JSONResponse(status_code=400, content={"error": "El operador es obligatorio"})

        s_min = shift_srv.hhmm_to_minutes(inicio)
        e_min = shift_srv.hhmm_to_minutes(termino)
        c_min = shift_srv.hhmm_to_minutes(colacion)

        if s_min is None or e_min is None or c_min is None:
            return JSONResponse(status_code=400, content={"error": "Horarios de inicio, término y colación deben tener formato HH:MM"})

        if not shift_srv.is_time_within_shift(c_min, s_min, e_min):
            return JSONResponse(status_code=400, content={"error": "La hora de colación debe estar dentro del rango de inicio y término del turno"})

        data = config.dict()
        mes_shift = shift_inst_srv.sync_shift_config_as_draft(data)
        json_repo.save_shift_config(data)
        return {"status": "ok", "config": get_shift_config(), "mes_shift": mes_shift}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error saving shift config: {str(e)}"})

# --- Staff Config ---
@router.get("/api/config/staff", dependencies=[Depends(verify_api_key)])
def get_staff_config():
    return shift_srv.get_staff_config()

@router.post("/api/config/staff/add", dependencies=[Depends(verify_api_key)])
def add_staff_member(member: StaffAddRemoveSchema):
    try:
        role = member.role.strip().lower()
        name = member.name.strip()

        if role not in ["supervisor", "operador"]:
            return JSONResponse(status_code=400, content={"error": "role debe ser 'supervisor' u 'operador'"})
        if not name:
            return JSONResponse(status_code=400, content={"error": "name es requerido"})

        staff = shift_srv.get_staff_config()
        key = "supervisores" if role == "supervisor" else "operadores"
        if any(str(v).strip().lower() == name.lower() for v in staff.get(key, [])):
            return JSONResponse(status_code=400, content={"error": f"{role} ya existe"})

        shift_srv.add_staff_member(role, name)
        return {"status": "ok", "staff": shift_srv.get_staff_config()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando personal: {str(e)}"})

@router.post("/api/config/staff/remove", dependencies=[Depends(verify_api_key)])
def remove_staff_member(member: StaffAddRemoveSchema):
    try:
        role = member.role.strip().lower()
        name = member.name.strip()

        if role not in ["supervisor", "operador"]:
            return JSONResponse(status_code=400, content={"error": "role debe ser 'supervisor' u 'operador'"})
        if not name:
            return JSONResponse(status_code=400, content={"error": "name es requerido"})

        staff = shift_srv.get_staff_config()
        key = "supervisores" if role == "supervisor" else "operadores"
        before = len(staff.get(key, []))
        
        shift_srv.remove_staff_member(role, name)
        
        staff_after = shift_srv.get_staff_config()
        if len(staff_after.get(key, [])) == before:
            return JSONResponse(status_code=404, content={"error": "No se encontró el registro a eliminar"})

        return {"status": "ok", "staff": staff_after}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error eliminando personal: {str(e)}"})

@router.post("/api/config/staff/update", dependencies=[Depends(verify_api_key)])
def update_staff_member(member: StaffUpdateSchema):
    try:
        role = member.role.strip().lower()
        old_name = member.old_name.strip()
        new_name = member.new_name.strip()

        if role not in ["supervisor", "operador"]:
            return JSONResponse(status_code=400, content={"error": "role debe ser 'supervisor' u 'operador'"})
        if not old_name or not new_name:
            return JSONResponse(status_code=400, content={"error": "old_name y new_name son requeridos"})

        staff = shift_srv.get_staff_config()
        key = "supervisores" if role == "supervisor" else "operadores"
        values = staff.get(key, [])

        if any(str(v).strip().lower() == new_name.lower() for v in values):
            return JSONResponse(status_code=400, content={"error": f"{role} ya existe"})

        if not any(str(v).strip().lower() == old_name.lower() for v in values):
            return JSONResponse(status_code=404, content={"error": "No se encontró el registro a modificar"})

        shift_srv.update_staff_member(role, old_name, new_name)
        return {"status": "ok", "staff": shift_srv.get_staff_config()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error modificando personal: {str(e)}"})

# --- Shift Presets ---
@router.get("/api/config/shift-presets", dependencies=[Depends(verify_api_key)])
def get_shift_presets():
    return shift_srv.get_shift_presets()

@router.post("/api/config/shift-presets", dependencies=[Depends(verify_api_key)])
def upsert_shift_preset(preset: ShiftPresetItemSchema):
    nombre = preset.nombre.strip()
    inicio = preset.inicio.strip()
    termino = preset.termino.strip()
    colacion = preset.colacion.strip()

    if not nombre:
        return JSONResponse(status_code=400, content={"error": "nombre es requerido"})

    if shift_srv.parse_hhmm_or_none(inicio) is None or shift_srv.parse_hhmm_or_none(termino) is None or shift_srv.parse_hhmm_or_none(colacion) is None:
        return JSONResponse(status_code=400, content={"error": "inicio, termino y colacion deben tener formato HH:MM"})

    try:
        presets = shift_srv.get_shift_presets()
        presets[nombre] = {
            "inicio": inicio,
            "termino": termino,
            "colacion": colacion,
            "line_fill_green_percent": preset.line_fill_green_percent,
            "line_fill_amber_percent": preset.line_fill_amber_percent,
        }
        shift_srv.save_shift_presets(presets)
        return {"status": "ok", "presets": shift_srv.get_shift_presets()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando preset: {str(e)}"})

# --- KPI Model ---
@router.get("/api/config/kpi-model", dependencies=[Depends(verify_api_key)])
def get_kpi_model():
    return kpi_srv.load_kpi_model()

@router.get("/api/config/kpi-model/template", dependencies=[Depends(verify_api_key)])
def get_kpi_model_template():
    return kpi_srv.default_kpi_model()

@router.post("/api/config/kpi-model", dependencies=[Depends(verify_api_key)])
def save_kpi_model_config(model: KpiModelSchema):
    try:
        kpi_srv.save_kpi_model(model.dict())
        return {"status": "ok", "model": kpi_srv.load_kpi_model()}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando modelo KPI: {str(e)}"})

@router.post("/api/config/kpi-model/upload", dependencies=[Depends(verify_api_key)])
async def upload_kpi_model_config(file: UploadFile = File(...)):
    try:
        content = await file.read()
        text = content.decode("utf-8-sig")
        payload = json.loads(text)
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"error": "Formato de archivo no válido"})
        kpi_srv.save_kpi_model(payload)
        return {"status": "ok", "model": kpi_srv.load_kpi_model()}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": f"No fue posible cargar el archivo: {str(e)}"})

# --- Consumo Programa ---
@router.get("/api/config/consumo-programa", dependencies=[Depends(verify_api_key)])
def get_consumo_program_config():
    program = prod_prog_srv.get_current_program_or_fallback()
    potential_table = sensors_ind.load_escuadria_potential_table()
    
    # Validation and formatting
    validation_error = None
    items = [i for i in (program.get("items") or []) if i.get("activo", True)]
    for i in range(len(items)):
        a = items[i]
        a_start = shift_srv.hhmm_to_minutes(a.get("inicio"))
        a_end = shift_srv.hhmm_to_minutes(a.get("termino"))
        if a_start is None or a_end is None:
            validation_error = f"Horario inválido en tramo {a.get('nombre') or a.get('id')}"
            break
        for j in range(i + 1, len(items)):
            b = items[j]
            b_start = shift_srv.hhmm_to_minutes(b.get("inicio"))
            b_end = shift_srv.hhmm_to_minutes(b.get("termino"))
            if b_start is None or b_end is None:
                validation_error = f"Horario inválido en tramo {b.get('nombre') or b.get('id')}"
                break
            if shift_srv._intervals_overlap(a_start, a_end, b_start, b_end):
                validation_error = f"Traslape de tramos entre '{a.get('nombre') or a.get('id')}' y '{b.get('nombre') or b.get('id')}'"
                break
                
    rows = [speed_srv._calc_consumo_item_with_potential(i, potential_table) for i in (program.get("items") or [])]
    active = speed_srv.get_active_consumo_program(datetime.now(), potential_table)
    
    return {
        "status": "ok",
        "program": {
            "version": program.get("version", 1),
            "machine_shares": {"cepilladora": 70, "sorter": 30},
            "items": rows,
            "shift_instance_id": program.get("shift_instance_id"),
            "shift_signature": program.get("shift_signature"),
            "shift_date": program.get("shift_date"),
            "shift_name": program.get("shift_name"),
            "updated_at": program.get("updated_at"),
            "source": program.get("source") or ("production_programs" if mes_program else "json_config"),
        },
        "active": active,
        "validation_error": validation_error,
        "lugloader_source_found": bool(potential_table.get("source_found")),
        "lugloader_source_file": potential_table.get("source_file"),
        "lugloader_warning": potential_table.get("warning"),
    }

@router.post("/api/config/consumo-programa", dependencies=[Depends(verify_api_key)])
async def save_consumo_program_config(request: Request):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"error": "Payload inválido"})

        to_save = payload.get("program") if isinstance(payload.get("program"), dict) else payload
        
        current_shift = shift_inst_srv.get_current_shift()
        if current_shift:
            active_shift = {
                "inicio": current_shift.get("inicio"),
                "termino": current_shift.get("termino"),
                "nombre": current_shift.get("nombre"),
                "id": current_shift.get("id"),
            }
        else:
            active_shift = json_repo.load_shift_config()
        if not active_shift:
            return JSONResponse(status_code=400, content={"error": "No hay un turno vigente configurado."})
        
        sh_start = shift_srv.hhmm_to_minutes(active_shift.get("inicio"))
        sh_end = shift_srv.hhmm_to_minutes(active_shift.get("termino"))
        if sh_start is None or sh_end is None:
            return JSONResponse(status_code=400, content={"error": "El horario del turno vigente no es válido."})

        # Parse items properly
        items = to_save.get("items")
        clean_items = []
        
        if isinstance(items, list) and len(items) > 0:
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    return JSONResponse(status_code=400, content={"error": f"El tramo en la posición {idx + 1} no es válido"})
                
                nombre = str(item.get("nombre") or f"Tramo {idx + 1}").strip()
                inicio = str(item.get("inicio") or "").strip()
                termino = str(item.get("termino") or "").strip()
                esc_cep = str(item.get("escuadria_cepilladora") or item.get("escuadria_cep") or "").strip().lower().replace(" ", "")
                esc_sort = str(item.get("escuadria_sorter") or "").strip().lower().replace(" ", "")

                if not inicio or not termino:
                    return JSONResponse(status_code=400, content={"error": f"Inicio y término son obligatorios en tramo '{nombre}'"})
                if not esc_cep or not esc_sort:
                    return JSONResponse(status_code=400, content={"error": f"Escuadría cepilladora y sorter son obligatorias en tramo '{nombre}'"})

                s_min = shift_srv.hhmm_to_minutes(inicio)
                e_min = shift_srv.hhmm_to_minutes(termino)
                if s_min is None or e_min is None:
                    return JSONResponse(status_code=400, content={"error": f"Horario inválido en tramo '{nombre}'"})

                # Validate tramo within active shift hours
                if not shift_srv.is_interval_within_shift(s_min, e_min, sh_start, sh_end):
                    return JSONResponse(status_code=400, content={"error": f"El tramo '{nombre}' ({inicio} - {termino}) está fuera del horario del turno ({active_shift.get('inicio')} - {active_shift.get('termino')})"})

                item_id = str(item.get("id") or f"program-{idx + 1}").strip()
                clean_items.append({
                    "id": item_id,
                    "nombre": nombre,
                    "inicio": inicio,
                    "termino": termino,
                    "escuadria_cepilladora": esc_cep,
                    "escuadria_sorter": esc_sort,
                    "activo": bool(item.get("activo", True)),
                })
        
        # Sort by start time
        clean_items.sort(key=lambda row: shift_srv.hhmm_to_minutes(row.get("inicio")) or 0)

        # Check overlaps
        overlap_error = None
        active_items = [i for i in clean_items if i.get("activo", True)]
        for i in range(len(active_items)):
            a = active_items[i]
            a_start = shift_srv.hhmm_to_minutes(a.get("inicio"))
            a_end = shift_srv.hhmm_to_minutes(a.get("termino"))
            for j in range(i + 1, len(active_items)):
                b = active_items[j]
                b_start = shift_srv.hhmm_to_minutes(b.get("inicio"))
                b_end = shift_srv.hhmm_to_minutes(b.get("termino"))
                if shift_srv._intervals_overlap(a_start, a_end, b_start, b_end):
                    overlap_error = f"Traslape de tramos entre '{a.get('nombre') or a.get('id')}' y '{b.get('nombre') or b.get('id')}'"
                    break
            if overlap_error:
                break
                
        if overlap_error:
            return JSONResponse(status_code=400, content={"error": overlap_error})

        # Metadata association
        meta = shift_srv.get_shift_metadata(datetime.now())
        normalized = {
            "version": int(to_save.get("version", 1)),
            "machine_shares": {"cepilladora": 70, "sorter": 30},
            "items": clean_items,
            "shift_signature": meta["shift_signature"],
            "shift_date": meta["shift_date"],
            "shift_name": meta["shift_name"],
            "updated_at": datetime.now().isoformat(),
        }

        json_repo.save_consumo_program(normalized)
        mes_program = None
        if current_shift and current_shift.get("id"):
            mes_program = prod_prog_srv.sync_program_from_legacy(int(current_shift["id"]), normalized)
        return {"status": "ok", "program": normalized, "mes_program": mes_program}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error guardando programación de consumo: {str(e)}"})

@router.get("/api/config/consumo-programa/active", dependencies=[Depends(verify_api_key)])
def get_consumo_program_active():
    potential_table = sensors_ind.load_escuadria_potential_table()
    active = speed_srv.get_active_consumo_program(datetime.now(), potential_table)
    return {
        "status": "ok",
        "active": active,
        "lugloader_source_found": bool(potential_table.get("source_found")),
        "lugloader_source_file": potential_table.get("source_file"),
        "lugloader_warning": potential_table.get("warning"),
    }

@router.get("/api/config/consumo-programa/preview", dependencies=[Depends(verify_api_key)])
def preview_consumo_program(escuadria_cepilladora: str, escuadria_sorter: str):
    esc_cep = str(escuadria_cepilladora).strip().lower().replace(" ", "")
    esc_sort = str(escuadria_sorter).strip().lower().replace(" ", "")
    if not esc_cep or not esc_sort:
        return JSONResponse(status_code=400, content={"error": "escuadria_cepilladora y escuadria_sorter son requeridas"})

    potential_table = sensors_ind.load_escuadria_potential_table()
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
        "preview": speed_srv._calc_consumo_item_with_potential(item, potential_table),
        "lugloader_source_found": bool(potential_table.get("source_found")),
        "lugloader_source_file": potential_table.get("source_file"),
        "lugloader_warning": potential_table.get("warning"),
    }

@router.get("/api/config/consumo-programa/kpis", dependencies=[Depends(verify_api_key)])
def get_consumo_program_kpis(fecha: str = None):
    try:
        from datetime import timedelta
        import core.mongo as mongo_core
        if mongo_core.db is None and not mongo_core.DEMO_MODE:
            return JSONResponse(status_code=503, content={"error": "Database unavailable"})

        if fecha:
            try:
                day_local = datetime.strptime(fecha, "%Y-%m-%d")
            except Exception:
                return JSONResponse(status_code=400, content={"error": "fecha debe tener formato YYYY-MM-DD"})
            hist_now_local = day_local + timedelta(days=1)
        else:
            now_local = datetime.now()
            day_local = datetime(now_local.year, now_local.month, now_local.day)
            hist_now_local = now_local

        kpis = kpi_srv.compute_consumo_program_kpis_for_day(day_local, now_local=hist_now_local)
        return {
            "status": "ok",
            **kpis,
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Error calculando KPI por programa: {str(e)}"})

# --- PostgreSQL Config Endpoints ---

@router.get("/api/config/supervisores", dependencies=[Depends(verify_api_key)])
def get_postgres_supervisores():
    """
    Obtiene la lista de supervisores activos desde PostgreSQL.
    """
    try:
        supervisores = pg_repo.get_supervisores()
        return supervisores
    except Exception as e:
        logger.error("Error al obtener supervisores de PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al obtener los supervisores de la base de datos."
        )

@router.get("/api/config/operadores", dependencies=[Depends(verify_api_key)])
def get_postgres_operadores():
    """
    Obtiene la lista de operadores activos desde PostgreSQL.
    """
    try:
        operadores = pg_repo.get_operadores()
        return operadores
    except Exception as e:
        logger.error("Error al obtener operadores de PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al obtener los operadores de la base de datos."
        )

@router.get("/api/config/productos", dependencies=[Depends(verify_api_key)])
def get_postgres_productos(linea: Optional[str] = None):
    """
    Obtiene la lista de productos activos desde PostgreSQL, opcionalmente filtrados por línea (CEPILLADORA, SORTER, AMBAS).
    """
    try:
        if linea:
            linea_upper = linea.strip().upper()
            if linea_upper not in ('CEPILLADORA', 'SORTER', 'AMBAS'):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="La línea especificada no es válida. Debe ser 'CEPILLADORA', 'SORTER' o 'AMBAS'."
                )
            productos = pg_repo.get_productos(linea=linea_upper)
        else:
            productos = pg_repo.get_productos()
        return productos
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error al obtener productos de PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al obtener los productos de la base de datos."
        )

@router.get("/api/config/escuadrias", dependencies=[Depends(verify_api_key)])
def get_postgres_escuadrias():
    """
    Obtiene la lista de escuadrias activas desde PostgreSQL.
    """
    try:
        escuadrias = pg_repo.get_escuadrias()
        return escuadrias
    except Exception as e:
        logger.error("Error al obtener escuadrias de PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al obtener las escuadrias de la base de datos."
        )

@router.post("/api/config/supervisores", dependencies=[Depends(verify_api_key)])
def create_postgres_supervisor(supervisor: PostgresSupervisorSchema):
    """
    Crea o activa un supervisor en PostgreSQL.
    """
    try:
        nombre = supervisor.nombre.strip()
        if not nombre:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El nombre del supervisor no puede estar vacío."
            )
        pg_repo.create_supervisor(nombre)
        return {"status": "ok", "message": f"Supervisor '{nombre}' creado o activado correctamente."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error al crear supervisor en PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al registrar el supervisor en la base de datos."
        )

@router.post("/api/config/operadores", dependencies=[Depends(verify_api_key)])
def create_postgres_operador(operador: PostgresOperadorSchema):
    """
    Crea o activa un operador en PostgreSQL.
    """
    try:
        nombre = operador.nombre.strip()
        if not nombre:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El nombre del operador no puede estar vacío."
            )
        pg_repo.create_operador(nombre)
        return {"status": "ok", "message": f"Operador '{nombre}' creado o activado correctamente."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error al crear operador en PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al registrar el operador en la base de datos."
        )

@router.post("/api/config/productos", dependencies=[Depends(verify_api_key)])
def create_postgres_producto(producto: PostgresProductoSchema):
    """
    Crea o activa un producto en PostgreSQL.
    """
    try:
        nombre = producto.nombre.strip()
        mercado = producto.mercado.strip()
        linea = producto.linea.strip().upper()

        if not nombre or not mercado or not linea:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El nombre, mercado y línea son campos requeridos."
            )
        if linea not in ('CEPILLADORA', 'SORTER', 'AMBAS'):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La línea debe ser 'CEPILLADORA', 'SORTER' o 'AMBAS'."
            )
        
        pg_repo.create_producto(nombre, mercado, linea)
        return {"status": "ok", "message": f"Producto '{nombre}' creado o activado correctamente."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error al crear producto en PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al registrar el producto en la base de datos."
        )

@router.post("/api/config/escuadrias", dependencies=[Depends(verify_api_key)])
def create_postgres_escuadria(escuadria: PostgresEscuadriaSchema):
    """
    Crea o activa una escuadria en PostgreSQL.
    """
    try:
        codigo = escuadria.codigo.strip()
        espesor = escuadria.espesor_mm
        ancho = escuadria.ancho_mm
        potencial = escuadria.potencial_lpm

        if not codigo:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El código de la escuadría es un campo requerido."
            )
        if potencial < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El potencial LPM debe ser mayor o igual a 0."
            )
        if espesor is not None and espesor <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El espesor debe ser mayor a 0."
            )
        if ancho is not None and ancho <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El ancho debe ser mayor a 0."
            )

        pg_repo.create_escuadria(codigo, espesor, ancho, potencial)
        return {"status": "ok", "message": f"Escuadría '{codigo}' creada o activada correctamente."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error al crear escuadría en PostgreSQL: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error interno al registrar la escuadría en la base de datos."
        )
