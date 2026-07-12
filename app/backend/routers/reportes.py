import json
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from typing import List, Dict, Any, Optional
import core.mongo as mongo
import core.stomp as stomp
import repositories.mongo_repository as mongo_repo
import services.report_service as report_srv
import services.shift_service as shift_srv
import industrial.sensors as sensors_ind
from core.security import verify_api_key
from routers.websocket import BsonEncoder

router = APIRouter(dependencies=[Depends(verify_api_key)])

def json_response(data):
    return Response(content=json.dumps(data, cls=BsonEncoder), media_type="application/json")

@router.get("/api/products")
def get_products():
    if mongo.db is None:
        return []
    
    # Reload/load product catalog
    products_raw = mongo_repo.get_all_products()
    catalog = {str(p['_id']): p for p in products_raw}
    
    return [{"id": k, "name": v.get('name'), "width": v.get('width_nominal')} 
            for k, v in catalog.items()]

@router.get("/api/history")
def get_history(days: int = 1):
    try:
        if mongo.db is None:
            if mongo.DEMO_MODE:
                import services.simulation_service as sim_srv
                snapshot = sim_srv.get_offline_sim_snapshot()
                return json_response(list((snapshot.get("meta") or {}).get("recent_pieces") or []))
            return []
            
        safe_days = max(1, min(days, 30))
        start_dt = datetime.now() - timedelta(days=safe_days)
        query = {"created_at": {"$gte": start_dt}}
        
        # Load catalog
        products_raw = mongo_repo.get_all_products()
        catalog = {str(p['_id']): p for p in products_raw}
        sensors_ind.load_sensor_mappings()
        
        recs = []
        cursor = mongo_repo.find_datalogger_products(query, sort=[("created_at", -1)], limit=100)
        for doc in cursor:
            doc['display_length'] = sensors_ind.extract_length(doc)
            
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
                p_info = catalog.get(p_id, {})
                doc['display_name'] = p_info.get('name', 'Sin Clasificar')
            
            recs.append(doc)
        return json_response(recs)
    except Exception as e:
        return json_response({"error": str(e)})

@router.get("/api/reports/details")
def get_period_details(start: str, end: str, limit: int = 100, skip: int = 0):
    res = report_srv.get_period_details(start, end, limit, skip)
    if "error" in res:
        if res["error"] == "Database unavailable":
            raise HTTPException(status_code=503, detail=res["error"])
        raise HTTPException(status_code=400, detail=res["error"])
    return json_response(res)

@router.get("/api/reports/summary")
def get_period_summary(start: str, end: str, force_live: bool = False):
    res = report_srv.get_period_summary(start, end, force_live=force_live)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    return res

@router.get("/api/reports/export")
def export_excel(start: str, end: str):
    output = report_srv.export_excel(start, end)
    if output is None:
        if mongo.db is None:
            raise HTTPException(status_code=503, detail="Database unavailable")
        raise HTTPException(status_code=404, detail="No data found or invalid range")
    
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=Reporte_DryMill_2.0_{start[:10]}.xlsx"}
    )

# --- Pieces Count / Calibration Telemetry ---

def _parse_escuadria_filter(escuadria_filter: str, tolerance_mm: float) -> list:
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
        tol = max(1.0, sensors_ind.safe_float(tolerance_mm))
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
    if mongo.db is None:
        return []
    try:
        cursor = mongo.db.dead_times.find(
            {"timestamp": {"$gte": start_dt - timedelta(minutes=30), "$lte": end_dt}},
            {"_id": 0, "timestamp": 1, "duration": 1},
        )
        filters = []
        for event in cursor:
            ts = event.get("timestamp")
            duration_sec = sensors_ind.safe_float(event.get("duration") or 0)
            if not isinstance(ts, datetime) or duration_sec <= 0:
                continue
            dead_end = ts + timedelta(seconds=duration_sec)
            if dead_end < start_dt or ts > end_dt:
                continue
            window_start = max(ts, start_dt)
            window_end = min(dead_end, end_dt)
            filters.append({"created_at": {"$gte": window_start, "$lte": window_end}})
        return filters
    except Exception:
        return []

@router.post("/api/pieces/count-batch")
async def count_pieces_batch(request: Request):
    try:
        items = await request.json()
        if not isinstance(items, list) or not items:
            return JSONResponse(status_code=400, content={"error": "Se esperaba array de items"})

        if mongo.db is None:
            degraded_results = []
            for item in items:
                pid = str(item.get("programId", ""))
                start_dt = shift_srv.parse_iso_or_none(str(item.get("start_iso", "") or ""))
                end_dt = shift_srv.parse_iso_or_none(str(item.get("end_iso", "") or ""))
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

        fo_cfg = report_srv.load_fo_restricciones_config()
        dim_tolerance_mm = sensors_ind.safe_float(fo_cfg.get("escuadria_dim_tolerance_mm") or 8.0)

        results = []
        for item in items:
            pid = str(item.get("programId", ""))
            start_dt = shift_srv.parse_iso_or_none(str(item.get("start_iso", "") or ""))
            end_dt   = shift_srv.parse_iso_or_none(str(item.get("end_iso", "")   or ""))
            if not pid or not start_dt or not end_dt or end_dt <= start_dt:
                continue

            clamp_to_last_active = str(item.get("clamp_to_last_active", "")).strip().lower() in {"1", "true", "yes", "on"}
            exclude_dead_times = str(item.get("exclude_dead_times", "")).strip().lower() in {"1", "true", "yes", "on"}
            include_stop = str(item.get("include_stop", "")).strip().lower() in {"1", "true", "yes", "on"}
            include_reject = str(item.get("include_reject", "")).strip().lower() in {"1", "true", "yes", "on"}
            effective_end_dt = end_dt
            if clamp_to_last_active:
                last_active_doc = mongo.db.datalogger_products.find_one(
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

            count = mongo.db.datalogger_products.count_documents(query)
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

@router.get("/api/pieces/count-period")
def get_pieces_count_period(
    start_iso: str,
    end_iso: str,
    clamp_to_last_active: bool = False,
    exclude_dead_times: bool = True,
    escuadria_filter: str = "",
    include_stop: bool = False,
    include_reject: bool = False
):
    try:
        start_dt = shift_srv.parse_iso_or_none(start_iso)
        end_dt = shift_srv.parse_iso_or_none(end_iso)
        
        if not start_dt or not end_dt:
            return JSONResponse(
                status_code=400,
                content={"error": "start_iso y end_iso deben ser timestamps ISO válidos"}
            )
        
        if mongo.db is None:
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
            last_active_doc = mongo.db.datalogger_products.find_one(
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

        dead_time_nor_filters = _build_dead_time_exclusion_filter(start_dt, effective_end_dt) if exclude_dead_times else []
        dead_time_windows_applied = len(dead_time_nor_filters)

        fo_cfg = report_srv.load_fo_restricciones_config()
        dim_tolerance_mm = sensors_ind.safe_float(fo_cfg.get("escuadria_dim_tolerance_mm") or 8.0)
        escuadria_dim_conditions = _parse_escuadria_filter(escuadria_filter, dim_tolerance_mm)
        escuadria_filter_applied = bool(escuadria_dim_conditions)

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
            if len(escuadria_dim_conditions) == 1:
                query["$and"] = escuadria_dim_conditions[0]["$and"]
            else:
                query["$or"] = escuadria_dim_conditions
        
        count = mongo.db.datalogger_products.count_documents(query)
        
        query_all = {
            "created_at": {
                "$gte": start_dt,
                "$lte": effective_end_dt
            }
        }
        rejected = mongo.db.datalogger_products.count_documents({**query_all, "reject": True})
        stopped = mongo.db.datalogger_products.count_documents({**query_all, "stop": True})
        evacuated = mongo.db.datalogger_products.count_documents({**query_all, "evacuate": True})
        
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

@router.get("/api/pieces/raw-counter")
def get_raw_pieces_counter(minutes: int = 60):
    safe_minutes = max(1, min(minutes, 24 * 60))
    now_dt = datetime.now()

    with stomp.raw_counter_lock:
        buckets = dict(stomp.raw_counter_state.get("minute_buckets") or {})
        connected = bool(stomp.raw_counter_state.get("connected"))
        started_at = stomp.raw_counter_state.get("started_at")
        last_event_at = stomp.raw_counter_state.get("last_event_at")
        last_error = stomp.raw_counter_state.get("last_error")
        total = int(stomp.raw_counter_state.get("total") or 0)
        topics = list(stomp.raw_counter_state.get("topics") or [])
        recent_events = list(stomp.raw_counter_state.get("recent_events") or [])

    cutoff = now_dt - timedelta(minutes=safe_minutes)
    series = []
    window_count = 0
    for minute_key in sorted(buckets.keys()):
        dt_key = shift_srv.parse_iso_or_none(minute_key)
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

@router.get("/api/pieces/counter-calibration")
def get_counter_calibration(minutes: int = 60):
    safe_minutes = max(5, min(minutes, 24 * 60))
    now_dt = datetime.now()
    cutoff_local = now_dt - timedelta(minutes=safe_minutes)

    with stomp.raw_counter_lock:
        stomp_buckets = dict(stomp.raw_counter_state.get("minute_buckets") or {})
        connected = bool(stomp.raw_counter_state.get("connected"))
        last_error = stomp.raw_counter_state.get("last_error")

    stomp_window: Dict[str, int] = {}
    for key, cnt in stomp_buckets.items():
        dt_key = shift_srv.parse_iso_or_none(key)
        if not isinstance(dt_key, datetime):
            continue
        if getattr(dt_key, "tzinfo", None) is not None:
            dt_key = dt_key.replace(tzinfo=None) - timedelta(hours=stomp.UTC_OFFSET_HOURS if hasattr(stomp, 'UTC_OFFSET_HOURS') else 3)
        if dt_key >= cutoff_local:
            stomp_window[key] = int(cnt or 0)
    stomp_window_total = sum(stomp_window.values())

    mongo_window: Dict[str, int] = {}
    mongo_window_total = 0
    mongo_error = None
    if mongo.db is not None:
        try:
            utc_cutoff = cutoff_local + timedelta(hours=stomp.UTC_OFFSET_HOURS if hasattr(stomp, 'UTC_OFFSET_HOURS') else 3)
            utc_now = now_dt + timedelta(hours=stomp.UTC_OFFSET_HOURS if hasattr(stomp, 'UTC_OFFSET_HOURS') else 3)
            epoch = datetime(1970, 1, 1)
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
            for doc in mongo.db.datalogger_products.aggregate(pipeline):
                ms = doc.get("_id")
                if ms is None:
                    continue
                local_dt = epoch + timedelta(milliseconds=int(ms)) - timedelta(hours=stomp.UTC_OFFSET_HOURS if hasattr(stomp, 'UTC_OFFSET_HOURS') else 3)
                minute_key = local_dt.strftime("%Y-%m-%dT%H:%M")
                cnt = int(doc.get("count") or 0)
                mongo_window[minute_key] = cnt
                mongo_window_total += cnt
        except Exception as exc:
            mongo_error = str(exc)

    all_keys = sorted(set(list(stomp_window.keys()) + list(mongo_window.keys())))
    series = []
    for key in all_keys:
        raw_val = stomp_window.get(key, 0)
        mongo_val = mongo_window.get(key, 0)
        delta = raw_val - mongo_val
        base = max(mongo_val, 1)
        delta_pct = round(abs(delta) / base * 100, 1)
        series.append({
            "minute": key,
            "stomp_raw": raw_val,
            "mongo_accepted": mongo_val,
            "delta": delta,
            "delta_pct": delta_pct,
            "alert": delta_pct > 5 and mongo_val > 0,
        })

    overall_delta = stomp_window_total - mongo_window_total
    overall_pct = round(abs(overall_delta) / max(mongo_window_total, 1) * 100, 1) if mongo_window_total > 0 else None

    return {
        "status": "ok",
        "window_minutes": safe_minutes,
        "stomp_connected": connected,
        "stomp_last_error": last_error,
        "stomp_window_total": stomp_window_total,
        "mongo_accepted_total": mongo_window_total,
        "mongo_available": mongo.db is not None,
        "mongo_error": mongo_error,
        "delta": overall_delta,
        "delta_pct": overall_pct,
        "alert": overall_pct is not None and overall_pct > 5 and mongo_window_total > 0,
        "series": series,
        "fields_available": [
            {"field": "created_at", "local_key": "at",       "desc": "Fecha/hora local (UTC-offset)"},
            {"field": "reject",     "local_key": "reject",   "desc": "Pieza rechazada"},
            {"field": "stop",       "local_key": "stop",     "desc": "Línea detenida"},
            {"field": "bin_id",     "local_key": "bin_id",   "desc": "Buzón destino"},
            {"field": "sensors.grading_sensor.mark_id", "local_key": "grade_id", "desc": "Grado asignado"},
            {"field": "sensors.thickness_sensor.value", "local_key": "thickness", "desc": "Espesor real"},
            {"field": "sensors.width_sensor.value",     "local_key": "width",    "desc": "Ancho real"},
        ],
        "note": "stomp_raw=piezas detectadas por scanner; mongo_accepted=stop!=True AND reject!=True en MongoDB",
    }

@router.get("/api/reports/trim-loss")
def get_trim_loss_report(start: str, end: str, force_live: bool = False):
    """
    Obtiene el reporte detallado y agrupado de pérdidas por despunte para un periodo.
    start y end en formato ISO (YYYY-MM-DD o YYYY-MM-DDTHH:MM:SS)
    """
    try:
        return report_srv.calculate_trim_loss_for_period(start, end, force_live=force_live)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

