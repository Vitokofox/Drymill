from typing import Optional
import json
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import JSONResponse, StreamingResponse
from datetime import datetime, timedelta
import services.speed_service as speed_srv
import services.shift_service as shift_srv
import repositories.sqlite_repository as sqlite_repo
from core.security import verify_api_key
from schemas.speed_schemas import SpeedShiftSeriesResponseSchema

router = APIRouter(dependencies=[Depends(verify_api_key)])

@router.get("/api/speed/shift-series", response_model=SpeedShiftSeriesResponseSchema)
def get_speed_shift_series(bucket_minutes: int = 10, fecha: str = None):
    """
    Retorna la velocidad real vs potencial dividida en buckets de tiempo para el turno indicado.
    - bucket_minutes: 1 | 10 | 30 | 60
    - fecha: YYYY-MM-DD (omitir = hoy)
    """
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        raise HTTPException(
            status_code=400,
            detail=f"bucket_minutes debe ser uno de {sorted(VALID)}"
        )
    if fecha is not None:
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="fecha debe tener formato YYYY-MM-DD"
            )

    # 4. Lectura preferente de PostgreSQL si existen datos válidos
    try:
        import repositories.postgres_turno_repository as pg_turno_repo
        
        now_local = datetime.now()
        if fecha:
            day_local = datetime.strptime(fecha, "%Y-%m-%d")
        else:
            day_local = now_local
            
        is_today = (day_local.date() == now_local.date())
        ref_time = now_local if is_today else (day_local + timedelta(hours=23, minutes=59))
        
        shift_info = shift_srv.get_shift_info(ref_time)
        shift_name = shift_info.get("name")
        shift_start = shift_info["start"]
        if not is_today:
            delta_days = (day_local.date() - shift_start.date()).days
            if delta_days != 0:
                shift_start = shift_start + timedelta(days=delta_days)
                
        fecha_turno = shift_start.date()
        pg_turno = pg_turno_repo.get_turno_by_fecha_y_nombre(fecha_turno, shift_name)
        
        if pg_turno:
            id_turno_pg = pg_turno.get("id_turno")
            pg_result = speed_srv.get_speed_series_from_postgres(id_turno_pg, bucket_minutes)
            if pg_result:
                return {
                    "status": "ok",
                    "bucket_minutes": bucket_minutes,
                    **pg_result,
                }
    except Exception as pg_err:
        # 5, 9. Si falla, registrar warning y continuar con el fallback
        from core.logging import logger
        logger.warning("Fallo al consultar velocidad desde PostgreSQL (usando cálculo dinámico como fallback): %s", pg_err, exc_info=True)

    # 5. Cálculo dinámico actual como fallback
    try:
        result = speed_srv.compute_speed_buckets_for_shift(bucket_minutes, fecha=fecha)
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
                    "bmw_pieces_total": 0,
                    "bmr_pieces_total": 0,
                    "lug_fill_percent": 0,
                    "top_product_id": "",
                    "top_product_name": "",
                },
                "items": [],
                "product_mix": [],
                "lug_counter": {"source": "plc_lug_counter_snapshots", "snapshots_count": 0},
                "degraded_mode": True,
            },
        )


@router.post("/api/speed/lug-counter-snapshot")
async def post_lug_counter_snapshot(request: Request):
    """
    Registra snapshot de acumulados PLC (BMW/BMR) para cálculo de % llenado lug.
    Payload esperado:
      {
        "captured_at": "2026-06-02T11:23:00",
        "source": "plc_watcher",
        "plc_ip": "192.168.2.10",
        "bmw_total": 12345,
        "bmr_total": 12111,
        "loader_operational": true,
        "speed_set_lpm": 128.0
      }
    """
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("Payload debe ser JSON objeto")

        captured_at_raw = str(payload.get("captured_at") or "").strip()
        if captured_at_raw:
            try:
                captured_at_dt = datetime.fromisoformat(captured_at_raw)
            except Exception:
                return JSONResponse(status_code=400, content={"error": "captured_at inválido (use ISO-8601)"})
        else:
            captured_at_dt = datetime.now()

        bmw_total = int(payload.get("bmw_total") or 0)
        bmr_total = int(payload.get("bmr_total") or 0)
        if bmw_total < 0 or bmr_total < 0:
            return JSONResponse(status_code=400, content={"error": "bmw_total y bmr_total deben ser >= 0"})

        shift_info = shift_srv.get_shift_info(captured_at_dt)
        shift_name = str(shift_info.get("name") or "Turno")
        shift_date = shift_info.get("start").strftime("%Y-%m-%d") if shift_info.get("start") else captured_at_dt.strftime("%Y-%m-%d")

        row_id = sqlite_repo.insert_lug_counter_snapshot(
            captured_at=captured_at_dt.isoformat(),
            shift_date=shift_date,
            shift_name=shift_name,
            source=str(payload.get("source") or "plc_watcher"),
            plc_ip=str(payload.get("plc_ip") or ""),
            bmw_total=bmw_total,
            bmr_total=bmr_total,
            loader_operational=payload.get("loader_operational") if isinstance(payload.get("loader_operational"), bool) else None,
            speed_set_lpm=float(payload.get("speed_set_lpm")) if payload.get("speed_set_lpm") is not None else None,
            payload_json=json.dumps(payload, ensure_ascii=False),
        )

        # Ingesta en paralelo a PostgreSQL
        try:
            import services.plc_ingest_service as plc_ingest_srv
            plc_ingest_srv.registrar_muestra_plc(payload)
        except Exception as pg_ex:
            from core.logging import logger
            logger.warning(
                "Fallo en la persistencia paralela de PLC a PostgreSQL (se continua sin interrumpir SQLite): %s",
                pg_ex,
                exc_info=True
            )

        return {
            "status": "ok",
            "id": row_id,
            "captured_at": captured_at_dt.isoformat(),
            "shift_date": shift_date,
            "shift_name": shift_name,
            "bmw_total": bmw_total,
            "bmr_total": bmr_total,
        }
    except ValueError as ve:
        return JSONResponse(status_code=400, content={"error": str(ve)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"No se pudo registrar snapshot: {str(e)}"})

@router.get("/api/speed/shift-series/export")
def export_speed_shift_series(bucket_minutes: int = 10, fecha: str = None, format: str = "csv"):
    """
    Descarga los buckets de velocidad como CSV o JSON.
    - format: csv | json
    """
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        raise HTTPException(
            status_code=400,
            detail=f"bucket_minutes debe ser uno de {sorted(VALID)}"
        )

    try:
        if format == "json":
            result = speed_srv.compute_speed_buckets_for_shift(bucket_minutes, fecha=fecha)
            date_tag = fecha or datetime.now().strftime("%Y-%m-%d")
            content = speed_srv.json.dumps({"status": "ok", "bucket_minutes": bucket_minutes, **result}, ensure_ascii=False, indent=2)
            return StreamingResponse(
                iter([content]),
                media_type="application/json",
                headers={"Content-Disposition": f"attachment; filename=velocidad_turno_{date_tag}_{bucket_minutes}min.json"},
            )
        
        # Default to CSV
        csv_content = speed_srv.generate_speed_csv_stream(bucket_minutes, fecha)
        date_tag = fecha or datetime.now().strftime("%Y-%m-%d")
        filename = f"velocidad_turno_{date_tag}_{bucket_minutes}min.csv"
        return StreamingResponse(
            iter([csv_content]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/speed/shift-series/archive")
def archive_speed_shift_series(bucket_minutes: int = 10, fecha: str = None, shift_id: Optional[int] = None):
    """
    Calcula y persiste en SQLite los buckets de velocidad para un turno.
    Permite consultar históricos sin recalcular desde MongoDB.
    """
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        raise HTTPException(
            status_code=400,
            detail=f"bucket_minutes debe ser uno de {sorted(VALID)}"
        )

    try:
        res = speed_srv.archive_speed_shift_series(
            bucket_minutes=bucket_minutes,
            fecha=fecha,
            shift_id=shift_id
        )
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/api/speed/program/{id_programa}")
def get_speed_series_by_program(id_programa: str, bucket_minutes: int = 10):
    """
    Retorna la serie de velocidad precalculada para un programa específico en PostgreSQL.
    """
    # 25. Validar bucket_minutes permitido: 1, 10, 30 o 60
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        raise HTTPException(
            status_code=400,
            detail=f"bucket_minutes debe ser uno de {sorted(VALID)}"
        )
        
    try:
        result = speed_srv.get_speed_series_by_program_from_postgres(id_programa, bucket_minutes)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=f"No se encontraron datos de velocidad para el programa {id_programa} con bucket {bucket_minutes}"
            )
        return {
            "status": "ok",
            "bucket_minutes": bucket_minutes,
            **result
        }
    except HTTPException:
        raise
    except Exception as e:
        from core.logging import logger
        logger.error("Error al consultar velocidad por programa: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/api/speed/turno/{id_turno}")
def get_speed_series_by_turno(id_turno: str, bucket_minutes: int = 10):
    """
    Retorna la serie de velocidad precalculada para un turno específico en PostgreSQL.
    """
    # 25. Validar bucket_minutes permitido: 1, 10, 30 o 60
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        raise HTTPException(
            status_code=400,
            detail=f"bucket_minutes debe ser uno de {sorted(VALID)}"
        )
        
    try:
        result = speed_srv.get_speed_series_from_postgres(id_turno, bucket_minutes)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=f"No se encontraron datos de velocidad para el turno {id_turno} con bucket {bucket_minutes}"
            )
        return {
            "status": "ok",
            "bucket_minutes": bucket_minutes,
            **result
        }
    except HTTPException:
        raise
    except Exception as e:
        from core.logging import logger
        logger.error("Error al consultar velocidad por turno: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

