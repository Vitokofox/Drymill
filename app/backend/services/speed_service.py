import time
import io
import csv
import logging
from datetime import datetime, timedelta, time
from typing import Dict, Any, List, Optional, Tuple
from core.config import UTC_OFFSET_HOURS, LINE_MAX_LPM
from core.logging import speed_logger
import core.mongo as mongo
import repositories.json_config_repository as json_repo
import repositories.mongo_repository as mongo_repo
import repositories.sqlite_repository as sqlite_repo
import services.shift_service as shift_srv
import services.turno_programa_service as turno_srv
import industrial.sensors as sensors_ind
import repositories.postgres_turno_repository as pg_turno_repo
import repositories.postgres_programa_repository as pg_prog_repo
import repositories.postgres_speed_repository as pg_speed_repo
from core.postgres import get_postgres_conn

def _calc_consumo_item_with_potential(item: dict, potential_table: dict) -> dict:
    base_lpm = sensors_ind.round_lpm(potential_table.get("base_lpm") or 140)
    pot_cep, src_cep = sensors_ind.calc_potential_lpm_for_escuadria(item.get("escuadria_cepilladora"), potential_table, base_lpm)
    pot_sort, src_sort = sensors_ind.calc_potential_lpm_for_escuadria(item.get("escuadria_sorter"), potential_table, base_lpm)
    mix_lpm = sensors_ind.round_lpm((sensors_ind.safe_float(pot_cep) * 0.7) + (sensors_ind.safe_float(pot_sort) * 0.3))
    
    db_pot_cep = sensors_ind.safe_float(item.get("potencial_cepilladora_lpm"))
    if db_pot_cep > 0:
        pot_cep = db_pot_cep
    db_pot_sort = sensors_ind.safe_float(item.get("potencial_sorter_lpm"))
    if db_pot_sort > 0:
        pot_sort = db_pot_sort
    db_pot_mix = sensors_ind.safe_float(item.get("potencial_mix_lpm"))
    if db_pot_mix > 0:
        mix_lpm = db_pot_mix

    out = dict(item)
    out.update({
        "share_cepilladora_percent": 70,
        "share_sorter_percent": 30,
        "potencial_cepilladora_lpm": sensors_ind.round_lpm(pot_cep),
        "potencial_sorter_lpm": sensors_ind.round_lpm(pot_sort),
        "potencial_mix_lpm": mix_lpm,
        "source_cepilladora": src_cep,
        "source_sorter": src_sort,
    })
    return out

def get_active_consumo_program(now: datetime = None, potential_table: dict = None):
    dt = now or datetime.now()
    minutes_now = (dt.hour * 60) + dt.minute
    import services.production_program_service as prod_prog_srv
    program = prod_prog_srv.get_current_program_or_fallback()
    table = potential_table or sensors_ind.load_escuadria_potential_table()
    for item in (program.get("items") or []):
        if not item.get("activo", True):
            continue
        start_min = shift_srv.hhmm_to_minutes(item.get("inicio"))
        end_min = shift_srv.hhmm_to_minutes(item.get("termino"))
        if start_min is None or end_min is None:
            continue
        intervals = shift_srv._split_interval_minutes(start_min, end_min)
        for i_start, i_end in intervals:
            if i_start <= minutes_now < i_end:
                return _calc_consumo_item_with_potential(item, table)
    return None

def _get_active_consumo_item_at_local_time(local_dt: datetime, program_items: list, potential_table: dict):
    minutes_now = local_dt.hour * 60 + local_dt.minute
    for item in program_items:
        if not item.get("activo", True):
            continue
        start_min = shift_srv.hhmm_to_minutes(item.get("inicio"))
        end_min = shift_srv.hhmm_to_minutes(item.get("termino"))
        if start_min is None or end_min is None:
            continue
        intervals = shift_srv._split_interval_minutes(start_min, end_min)
        for i_start, i_end in intervals:
            if i_start <= minutes_now < i_end:
                return _calc_consumo_item_with_potential(item, potential_table)
    return None

def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default

def _parse_iso_local(value: str) -> Optional[datetime]:
    try:
        if not value:
            return None
        return datetime.fromisoformat(str(value))
    except Exception:
        return None

def _counter_at_or_before(samples: List[Tuple[datetime, int]], ref_dt: datetime) -> Optional[int]:
    current: Optional[int] = None
    for ts, val in samples:
        if ts <= ref_dt:
            current = val
        else:
            break
    return current

def _speed_set_at_or_before(samples: List[Tuple[datetime, float]], ref_dt: datetime) -> Optional[float]:
    current: Optional[float] = None
    for ts, val in samples:
        if ts <= ref_dt:
            current = val
        else:
            break
    return current

def _compute_lug_piece_deltas(
    bmw_samples: List[Tuple[datetime, int]],
    bmr_samples: List[Tuple[datetime, int]],
    start_dt: datetime,
    end_dt: datetime,
) -> Tuple[int, int]:
    bmw_start = _counter_at_or_before(bmw_samples, start_dt)
    if bmw_start is None:
        for ts, val in bmw_samples:
            if start_dt <= ts <= end_dt:
                bmw_start = val
                break
    bmw_end = _counter_at_or_before(bmw_samples, end_dt)

    bmr_start = _counter_at_or_before(bmr_samples, start_dt)
    if bmr_start is None:
        for ts, val in bmr_samples:
            if start_dt <= ts <= end_dt:
                bmr_start = val
                break
    bmr_end = _counter_at_or_before(bmr_samples, end_dt)

    bmw_delta = 0
    bmr_delta = 0
    if bmw_start is not None and bmw_end is not None:
        bmw_delta = max(0, int(bmw_end) - int(bmw_start))
    if bmr_start is not None and bmr_end is not None:
        bmr_delta = max(0, int(bmr_end) - int(bmr_start))
    return bmw_delta, bmr_delta

def _compute_shift_product_mix(utc_start: datetime, utc_end: datetime) -> List[Dict[str, Any]]:
    if mongo.db is None:
        return []

    try:
        pipeline = [
            {
                "$match": {
                    "created_at": {"$gte": utc_start, "$lte": utc_end},
                    "reject": {"$ne": True},
                    "stop": {"$ne": True},
                }
            },
            {
                "$group": {
                    "_id": "$product_id",
                    "pieces_count": {"$sum": 1},
                }
            },
            {"$sort": {"pieces_count": -1}},
            {"$limit": 30},
        ]
        grouped = list(mongo.db.datalogger_products.aggregate(pipeline, allowDiskUse=True))
    except Exception:
        return []

    if not grouped:
        return []

    total = sum(_safe_int(row.get("pieces_count"), 0) for row in grouped)
    products = mongo_repo.get_all_products()
    catalog = {str(p.get("_id")): p for p in products}

    out: List[Dict[str, Any]] = []
    for row in grouped:
        pid_raw = row.get("_id")
        pid = str(pid_raw) if pid_raw is not None else ""
        meta = catalog.get(pid) or {}
        pname = str(meta.get("name") or meta.get("nombre") or pid or "Sin producto")
        cnt = _safe_int(row.get("pieces_count"), 0)
        share = round((cnt / total * 100.0), 2) if total > 0 else 0.0
        out.append(
            {
                "product_id": pid,
                "product_name": pname,
                "pieces_count": cnt,
                "share_percent": share,
            }
        )

    return out

def compute_speed_buckets_for_shift(bucket_minutes: int, shift_id: Optional[int] = None, fecha: str = None) -> dict:
    VALID_BUCKETS = {1, 10, 30, 60}
    if bucket_minutes not in VALID_BUCKETS:
        bucket_minutes = 10

    now_local = datetime.now()
    resolved_shift_id = shift_id
    warning_msg = None

    # PostgreSQL shift resolution
    import repositories.postgres_turno_repository as pg_turno_repo
    import repositories.postgres_programa_repository as pg_prog_repo
    from datetime import timezone

    pg_shift = None
    if resolved_shift_id is not None:
        if isinstance(resolved_shift_id, str) and len(resolved_shift_id) == 36:
            pg_shift = pg_turno_repo.get_turno_by_id(resolved_shift_id)
            if pg_shift:
                resolved_shift_id = None  # Clear so it doesn't trigger SQLite logic
    else:
        # Check active shift in PostgreSQL
        pg_shift = pg_turno_repo.get_turno_activo()
        if pg_shift:
            if fecha and str(pg_shift.get("fecha_turno")) != fecha:
                pg_shift = None

        if not pg_shift and fecha:
            # Query by date
            conn = pg_turno_repo.get_postgres_conn()
            if conn:
                try:
                    with conn:
                        with conn.cursor(row_factory=pg_turno_repo.dict_row) as cur:
                            cur.execute("SELECT * FROM turnos WHERE fecha_turno = %s LIMIT 2;", (fecha,))
                            rows = pg_turno_repo._serialize_rows(cur.fetchall())
                            if len(rows) == 1:
                                pg_shift = rows[0]
                            elif len(rows) > 1:
                                warning_msg = f"Múltiples turnos encontrados para la fecha {fecha} en PostgreSQL. Se requiere shift_id."
                except Exception as pg_ex:
                    speed_logger.warning("Error querying turnos in compute_speed_buckets_for_shift: %s", pg_ex)
                finally:
                    conn.close()

    if pg_shift:
        dt_start = datetime.fromisoformat(pg_shift["hora_inicio"]) if isinstance(pg_shift["hora_inicio"], str) else pg_shift["hora_inicio"]
        if dt_start.tzinfo is not None:
            shift_start = dt_start.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(hours=UTC_OFFSET_HOURS)
        else:
            shift_start = dt_start

        dt_end = datetime.fromisoformat(pg_shift["hora_fin"]) if isinstance(pg_shift["hora_fin"], str) else pg_shift["hora_fin"]
        if dt_end.tzinfo is not None:
            shift_end = dt_end.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(hours=UTC_OFFSET_HOURS)
        else:
            shift_end = dt_end

        # Default colación start/end based on shift properties or standard fallbacks
        colacion_time = pg_shift.get("hora_colacion")
        if colacion_time:
            if isinstance(colacion_time, str):
                parts = colacion_time.split(":")
                ch, cm = int(parts[0]), int(parts[1])
            else:
                ch, cm = colacion_time.hour, colacion_time.minute
        else:
            ch, cm = 13, 0
            if pg_shift.get("jornada") == "NOCHE":
                ch, cm = 1, 0
            
        colacion_start = shift_start.replace(hour=ch, minute=cm, second=0, microsecond=0)
        if colacion_start < shift_start:
            colacion_start += timedelta(days=1)
        colacion_end = colacion_start + timedelta(minutes=30)

        shift_info = {
            "name": pg_shift["turno"],
            "start": shift_start,
            "end": shift_end,
            "colacion_start": colacion_start,
            "colacion_end": colacion_end,
        }

        if pg_shift["estado"] in {"CERRADO", "ARCHIVADO"}:
            effective_end = shift_end
        else:
            effective_end = min(now_local, shift_end)
    else:
        from core.sqlite import get_sqlite_conn
        if resolved_shift_id is None and fecha:
            with get_sqlite_conn() as conn:
                rows = conn.execute(
                    "SELECT id FROM shift_instances WHERE start_time LIKE ?",
                    (f"{fecha}%",)
                ).fetchall()
                if len(rows) == 1:
                    resolved_shift_id = int(rows[0]["id"])
                elif len(rows) > 1:
                    warning_msg = f"Múltiples turnos encontrados para la fecha {fecha}. Se requiere shift_id para evitar ambigüedad."

        if resolved_shift_id is None:
            import repositories.shift_instance_repository as shift_repo
            active_shift = shift_repo.get_active_shift_instance()
            if active_shift:
                if not fecha:
                    resolved_shift_id = int(active_shift["id"])
                else:
                    active_start = active_shift.get("start_time")
                    if active_start and active_start.startswith(fecha):
                        resolved_shift_id = int(active_shift["id"])

        if resolved_shift_id is not None:
            import repositories.shift_instance_repository as shift_repo
            shift_inst = shift_repo.get_shift_instance_by_id(resolved_shift_id)
            if not shift_inst:
                raise ValueError(f"No se encontró el turno con ID {resolved_shift_id}")

            if shift_inst["start_time"]:
                shift_start = datetime.fromisoformat(shift_inst["start_time"])
            else:
                sh, sm = map(int, shift_inst["inicio"].split(":"))
                shift_start = datetime.now().replace(hour=sh, minute=sm, second=0, microsecond=0)

            if shift_inst["end_time"]:
                shift_end = datetime.fromisoformat(shift_inst["end_time"])
            else:
                sh, sm = map(int, shift_inst["inicio"].split(":"))
                eh, em = map(int, shift_inst["termino"].split(":"))
                shift_end = shift_start.replace(hour=eh, minute=em, second=0, microsecond=0)
                if shift_end <= shift_start:
                    shift_end += timedelta(days=1)

            ch, cm = map(int, shift_inst["colacion"].split(":"))
            colacion_start = shift_start.replace(hour=ch, minute=cm, second=0, microsecond=0)
            if colacion_start < shift_start:
                colacion_start += timedelta(days=1)
            colacion_end = colacion_start + timedelta(minutes=30)

            shift_info = {
                "name": shift_inst["nombre"],
                "start": shift_start,
                "end": shift_end,
                "colacion_start": colacion_start,
                "colacion_end": colacion_end,
            }

            if shift_inst["status"] in {"CLOSED", "ARCHIVED"}:
                effective_end = shift_end
            else:
                effective_end = min(now_local, shift_end)
        else:
            if fecha:
                try:
                    day_local = datetime.strptime(fecha, "%Y-%m-%d")
                except ValueError:
                    day_local = datetime(now_local.year, now_local.month, now_local.day)
            else:
                day_local = datetime(now_local.year, now_local.month, now_local.day)

            is_today = (day_local.date() == now_local.date())
            ref_time = now_local if is_today else (day_local + timedelta(hours=23, minutes=59))
            shift_info = shift_srv.get_shift_info(ref_time)

            shift_start = shift_info["start"]
            shift_end = shift_info["end"]

            if not is_today:
                delta_days = (day_local.date() - shift_start.date())
                if delta_days.days != 0:
                    shift_start = shift_start + timedelta(days=delta_days.days)
                    shift_end = shift_end + timedelta(days=delta_days.days)

            if is_today:
                effective_end = min(now_local, shift_end)
            else:
                effective_end = shift_end

    if effective_end <= shift_start:
        res = {
            "shift": {
                "name": shift_info.get("name"),
                "start": shift_start.isoformat(),
                "end": shift_end.isoformat(),
                "effective_end": effective_end.isoformat(),
                "shift_instance_id": pg_shift["id_turno"] if pg_shift else resolved_shift_id,
                "production_program_id": None,
                "source": "postgres" if pg_shift else ("production_programs" if resolved_shift_id is not None else "json_config"),
            },
            "summary": {
                "real_lpm_avg": 0.0,
                "potential_lpm_avg": 0.0,
                "cumplimiento_percent": 0.0,
                "pieces_total": 0,
                "expected_total": 0.0,
                "bmw_pieces_total": 0,
                "bmr_pieces_total": 0,
                "lug_fill_percent": 0.0,
                "top_product_id": "",
                "top_product_name": "",
            },
            "items": [],
            "product_mix": [],
            "lug_counter": {
                "source": "plc_lug_counter_snapshots",
                "snapshots_count": 0,
            },
            "degraded_mode": False,
        }
        if warning_msg:
            res["warning"] = warning_msg
        return res

    if pg_shift:
        pg_programs = pg_prog_repo.list_programas_by_turno(pg_shift["id_turno"])
        program_items = []
        for p in pg_programs:
            h_ini_dt = datetime.fromisoformat(p["hora_inicio"]) if isinstance(p["hora_inicio"], str) else p["hora_inicio"]
            if h_ini_dt.tzinfo is not None:
                h_ini_local = h_ini_dt.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(hours=UTC_OFFSET_HOURS)
            else:
                h_ini_local = h_ini_dt

            if p.get("hora_fin"):
                h_fin_dt = datetime.fromisoformat(p["hora_fin"]) if isinstance(p["hora_fin"], str) else p["hora_fin"]
                if h_fin_dt.tzinfo is not None:
                    h_fin_local = h_fin_dt.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(hours=UTC_OFFSET_HOURS)
                else:
                    h_fin_local = h_fin_dt
            else:
                h_fin_local = shift_end

            program_items.append({
                "id": str(p["id_programa"]),
                "nombre": f"Prog {p['orden_programa']}",
                "inicio": h_ini_local.strftime("%H:%M"),
                "termino": h_fin_local.strftime("%H:%M"),
                "escuadria_cepilladora": p.get("escuadria_cepilladora"),
                "escuadria_sorter": p.get("escuadria_sorter"),
                "hora_colacion": p.get("hora_colacion"),
                "potencial_cepilladora_lpm": float(p.get("potencial_cepilladora_lpm") or 0.0),
                "potencial_sorter_lpm": float(p.get("potencial_sorter_lpm") or 0.0),
                "potencial_mix_lpm": float(p.get("potencial_lpm") or 0.0),
                "activo": p["estado"] in {"ACTIVO", "CERRADO"}
            })
    else:
        if resolved_shift_id is not None:
            import services.production_program_service as prod_prog_srv
            program = prod_prog_srv.get_program_for_shift_or_fallback(resolved_shift_id)
        else:
            program = json_repo.load_consumo_program_raw()
            if isinstance(program, dict) and "source" not in program:
                program["source"] = "json_config"

        program_items = [i for i in (program.get("items") or []) if i.get("activo", True)]

    potential_table = sensors_ind.load_escuadria_potential_table()

    buckets = []
    cursor_local = shift_start
    colacion_start: datetime = shift_info["colacion_start"]
    colacion_end: datetime = shift_info["colacion_end"]

    # Sobrescribir colación si el turno tiene hora_colacion configurada
    if pg_shift and pg_shift.get("hora_colacion"):
        try:
            hc_str = pg_shift["hora_colacion"]
            if isinstance(hc_str, time):
                hc_time = hc_str
            else:
                hc_time = datetime.strptime(str(hc_str)[:5], "%H:%M").time()
            
            # Asumimos que la colación es en la misma fecha del inicio del turno, 
            # a menos que sea turno noche y la hora sea menor a las 12 (ej. 01:00 am)
            c_date = shift_start.date()
            if shift_start.time() > hc_time and hc_time.hour < 12:
                c_date = c_date + timedelta(days=1)
                
            colacion_start = datetime.combine(c_date, hc_time)
            colacion_end = colacion_start + timedelta(minutes=30)
            
            speed_logger.info(f"Usando hora_colacion del turno: {colacion_start} a {colacion_end}")
        except Exception as e:
            speed_logger.warning(f"Error parseando hora_colacion del turno: {e}")

    db_available = mongo_repo.is_db_available()
    degraded = not db_available

    # Snapshots PLC acumulados (BMW/BMR) persistidos por backend.
    snap_start_iso = (shift_start - timedelta(minutes=15)).isoformat()
    snap_end_iso = effective_end.isoformat()
    lug_snapshots = sqlite_repo.get_lug_counter_snapshots_in_range(snap_start_iso, snap_end_iso)
    bmw_samples: List[Tuple[datetime, int]] = []
    bmr_samples: List[Tuple[datetime, int]] = []
    speed_set_samples: List[Tuple[datetime, float]] = []
    for snap in lug_snapshots:
        ts = _parse_iso_local(str(snap.get("captured_at") or ""))
        if not isinstance(ts, datetime):
            continue
        bmw_samples.append((ts, _safe_int(snap.get("bmw_total"), 0)))
        bmr_samples.append((ts, _safe_int(snap.get("bmr_total"), 0)))
        if snap.get("speed_set_lpm") is not None:
            speed_set_samples.append((ts, float(snap["speed_set_lpm"])))
    bmw_samples.sort(key=lambda x: x[0])
    bmr_samples.sort(key=lambda x: x[0])
    speed_set_samples.sort(key=lambda x: x[0])

    utc_start = shift_start + timedelta(hours=UTC_OFFSET_HOURS)
    utc_end = effective_end + timedelta(hours=UTC_OFFSET_HOURS)
    product_mix = _compute_shift_product_mix(utc_start, utc_end) if db_available else []
    top_product = product_mix[0] if product_mix else {}
    top_product_id = top_product.get("product_id")
    top_product_name = top_product.get("product_name")

    while cursor_local < effective_end:
        bk_start = cursor_local
        bk_end = min(cursor_local + timedelta(minutes=bucket_minutes), effective_end)
        cursor_local = bk_end

        mid_local = bk_start + timedelta(seconds=(bk_end - bk_start).total_seconds() / 2)
        active_item = _get_active_consumo_item_at_local_time(mid_local, program_items, potential_table)

        if active_item and active_item.get("hora_colacion"):
            col_val = active_item.get("hora_colacion")
            if isinstance(col_val, str):
                ch, cm = map(int, col_val.split(":")[:2])
            else:
                ch, cm = col_val.hour, col_val.minute
            
            c_start = shift_start.replace(hour=ch, minute=cm, second=0, microsecond=0)
            if c_start < shift_start:
                c_start += timedelta(days=1)
            c_end = c_start + timedelta(minutes=30)
        else:
            c_start = shift_info["colacion_start"]
            c_end = shift_info["colacion_end"]

        if bk_end <= c_start or bk_start >= c_end:
            pass
        else:
            if bk_start >= c_start and bk_end <= c_end:
                continue
            if bk_start < c_start < bk_end:
                bk_end = c_start
            elif c_start <= bk_start < c_end:
                bk_start = c_end
                if bk_start >= effective_end:
                    continue

        real_minutes = max(0.0, (bk_end - bk_start).total_seconds() / 60.0)
        if real_minutes <= 0:
            continue

        pieces_count = 0
        piece_timestamps = []
        bk_start_utc = bk_start + timedelta(hours=UTC_OFFSET_HOURS)
        bk_end_utc = bk_end + timedelta(hours=UTC_OFFSET_HOURS)
        
        if db_available:
            timestamps = mongo_repo.get_pieces_timestamps(bk_start_utc, bk_end_utc)
            if timestamps is not None:
                piece_timestamps = timestamps
                pieces_count = len(piece_timestamps)
            else:
                degraded = True
        else:
            degraded = True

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
            potential_lpm = sensors_ind.safe_float(active_item.get("potencial_mix_lpm"))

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

        bmw_delta, bmr_delta = _compute_lug_piece_deltas(bmw_samples, bmr_samples, bk_start, bk_end)
        lug_fill_pct = (bmw_delta / bmr_delta * 100.0) if bmr_delta > 0 else 0.0

        speed_prog = _speed_set_at_or_before(speed_set_samples, bk_end)
        if speed_prog is None:
            speed_prog = potential_lpm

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
            "speed_programmed": round(speed_prog, 2),
            "cumplimiento_percent": round(min(cumplimiento, 200.0), 2),
            "pieces_count": int(pieces_count),
            "feed_missing_pieces": round(feed_missing_pieces, 2),
            "expected_pieces": round(expected_pieces, 1),
            "bmw_pieces_count": int(bmw_delta),
            "bmr_pieces_count": int(bmr_delta),
            "lug_fill_percent": round(min(max(lug_fill_pct, 0.0), 200.0), 2),
            "mongo_pieces_count": int(pieces_count),
            "top_product_id": top_product_id or "",
            "top_product_name": top_product_name or "",
            "_degraded": degraded,
        })

    total_pieces = sum(b["pieces_count"] for b in buckets)
    total_bmw = sum(_safe_int(b.get("bmw_pieces_count"), 0) for b in buckets)
    total_bmr = sum(_safe_int(b.get("bmr_pieces_count"), 0) for b in buckets)
    total_expected = sum(b["expected_pieces"] for b in buckets)
    real_values = [b["real_lpm"] for b in buckets if b["real_lpm"] > 0]
    pot_values = [b["potential_lpm"] for b in buckets if b["potential_lpm"] > 0]
    prog_values = [b["speed_programmed"] for b in buckets if b.get("speed_programmed") is not None and b["speed_programmed"] > 0]
    real_avg = round(sum(real_values) / len(real_values), 2) if real_values else 0.0
    pot_avg = round(sum(pot_values) / len(pot_values), 2) if pot_values else 0.0
    prog_avg = round(sum(prog_values) / len(prog_values), 2) if prog_values else 0.0
    global_cumpl = round((real_avg / pot_avg * 100.0), 2) if pot_avg > 0 else 0.0
    global_lug_fill = round((total_bmw / total_bmr * 100.0), 2) if total_bmr > 0 else 0.0
    has_degraded = any(b.get("_degraded") for b in buckets)

    for b in buckets:
        b.pop("_degraded", None)

    res_dict = {
        "shift": {
            "name": shift_info.get("name"),
            "start": shift_start.isoformat(),
            "end": shift_end.isoformat(),
            "effective_end": effective_end.isoformat(),
            "shift_instance_id": pg_shift["id_turno"] if pg_shift else program.get("shift_instance_id"),
            "production_program_id": None if pg_shift else program.get("production_program_id"),
            "source": "postgres" if pg_shift else program.get("source"),
        },
        "summary": {
            "real_lpm_avg": real_avg,
            "potential_lpm_avg": pot_avg,
            "speed_programmed_avg": prog_avg,
            "cumplimiento_percent": global_cumpl,
            "pieces_total": total_pieces,
            "expected_total": round(total_expected, 1),
            "bmw_pieces_total": int(total_bmw),
            "bmr_pieces_total": int(total_bmr),
            "lug_fill_percent": global_lug_fill,
            "top_product_id": top_product_id or "",
            "top_product_name": top_product_name or "",
        },
        "items": buckets,
        "product_mix": product_mix,
        "lug_counter": {
            "source": "plc_lug_counter_snapshots",
            "snapshots_count": len(lug_snapshots),
        },
        "degraded_mode": has_degraded or (not db_available),
    }
    if warning_msg:
        res_dict["warning"] = warning_msg

    # Calculate and attach per-program KPIs and global summary weighted by minutos_programa_maquina_base
    try:
        shift_id_for_kpis = None
        if pg_shift:
            shift_id_for_kpis = pg_shift.get('id_turno')
        elif program and program.get('shift_instance_id'):
            shift_id_for_kpis = program.get('shift_instance_id')
            
        if shift_id_for_kpis:
            import services.turno_programa_service as turno_srv
            programas_kpis = turno_srv.obtener_programas_con_kpis(str(shift_id_for_kpis))
            
            # Recalculate dynamic KPIs using the buckets in memory to ensure realtime accuracy
            if programas_kpis and buckets:
                from collections import defaultdict
                prog_buckets = defaultdict(list)
                for b in buckets:
                    prog_buckets[str(b.get("program_id"))].append(b)
                    
                for p in programas_kpis:
                    pid = str(p.get("id_programa"))
                    bs = prog_buckets.get(pid, [])
                    
                    minutos_base = len(bs) * bucket_minutes
                    minutos_operativo = 0.0
                    minutos_detenido = 0.0
                    lugs_total = 0
                    lugs_llenos = 0
                    sum_vel_real_ponderada = 0.0
                    
                    for b in bs:
                        lugs_tot = int(b.get("bmr_pieces_count", 0))
                        lugs_llen = int(b.get("bmw_pieces_count", 0))
                        vel_real = float(b.get("real_lpm", 0))
                        pieces = int(b.get("pieces_count", 0))
                        
                        # Approximating operating vs stopped based on bucket_minutes
                        if pieces > 0 or vel_real > 0 or lugs_tot > 0:
                            minutos_operativo += bucket_minutes
                        else:
                            minutos_detenido += bucket_minutes
                            
                        lugs_total += lugs_tot
                        lugs_llenos += lugs_llen
                        sum_vel_real_ponderada += vel_real * bucket_minutes
                        
                    p["minutos_programa_maquina_base"] = round(minutos_base, 2)
                    p["minutos_operativo_programa"] = round(minutos_operativo, 2)
                    p["minutos_detenido_programa"] = round(minutos_detenido, 2)
                    p["lugs_total_programa"] = lugs_total
                    p["lugs_llenos_programa"] = lugs_llenos
                    
                    if minutos_base > 0:
                        p["velocidad_real_limpia_lpm"] = round(sum_vel_real_ponderada / minutos_base, 2)
                        p["disponibilidad_programa_percent"] = round((minutos_operativo / minutos_base) * 100.0, 2)
            
            res_dict["programas_kpis"] = programas_kpis
            if programas_kpis:
                res_dict["global_summary"] = turno_srv.calcular_kpis_globales_ponderados(programas_kpis)
    except Exception as e:
        speed_logger.error(f"Error calculating per-program KPIs in compute_speed_buckets_for_shift: {e}")
    return res_dict


def find_pg_program_with_max_overlap(pg_programs: list, bk_start: datetime, bk_end: datetime) -> Optional[dict]:
    """
    Busca el programa en PostgreSQL con el que el bucket tiene mayor intersección temporal.
    Si hay empate 50/50, lo asigna al programa que inicia dentro del bucket.
    """
    bk_start_naive = bk_start.replace(tzinfo=None) if bk_start.tzinfo else bk_start
    bk_end_naive = bk_end.replace(tzinfo=None) if bk_end.tzinfo else bk_end
    
    max_overlap_seconds = -1.0
    best_program = None
    best_program_starts_in_bucket = False
    
    for p in pg_programs:
        h_ini_raw = p.get("hora_inicio")
        h_fin_raw = p.get("hora_fin")
        
        h_ini = None
        if h_ini_raw:
            if isinstance(h_ini_raw, datetime):
                h_ini = h_ini_raw.replace(tzinfo=None)
            else:
                h_ini = datetime.fromisoformat(str(h_ini_raw)).replace(tzinfo=None)
                
        h_fin = None
        if h_fin_raw:
            if isinstance(h_fin_raw, datetime):
                h_fin = h_fin_raw.replace(tzinfo=None)
            else:
                h_fin = datetime.fromisoformat(str(h_fin_raw)).replace(tzinfo=None)
        else:
            h_fin = bk_end_naive
            
        # Calcular intersección
        overlap_start = max(bk_start_naive, h_ini)
        overlap_end = min(bk_end_naive, h_fin)
        
        overlap_seconds = 0.0
        if overlap_start < overlap_end:
            overlap_seconds = (overlap_end - overlap_start).total_seconds()
            
        if overlap_seconds > 0:
            starts_in_bucket = (bk_start_naive <= h_ini < bk_end_naive)
            
            # Mayor intersección o empate 50/50 (el que inicia dentro del bucket)
            if overlap_seconds > max_overlap_seconds:
                max_overlap_seconds = overlap_seconds
                best_program = p
                best_program_starts_in_bucket = starts_in_bucket
            elif overlap_seconds == max_overlap_seconds:
                if starts_in_bucket and not best_program_starts_in_bucket:
                    best_program = p
                    best_program_starts_in_bucket = True
                    
    return best_program

def archive_speed_shift_series(bucket_minutes: int = 10, fecha: str = None, shift_id: Optional[int] = None) -> dict:
    # 25. Validar bucket_minutes permitido: 1, 10, 30 o 60
    VALID = {1, 10, 30, 60}
    if bucket_minutes not in VALID:
        raise ValueError(f"bucket_minutes debe ser uno de {sorted(VALID)}")

    result = compute_speed_buckets_for_shift(
        bucket_minutes=bucket_minutes,
        shift_id=shift_id,
        fecha=fecha
    )
    if shift_id is None and fecha and result.get("warning") and "Múltiples turnos" in result.get("warning", ""):
        raise ValueError(f"Existen múltiples turnos para la fecha {fecha}. Debe especificar shift_id para archivar sin ambigüedad.")

    items = result.get("items") or []
    shift = result.get("shift") or {}
    date_tag = fecha or datetime.now().strftime("%Y-%m-%d")
    shift_name = shift.get("name") or "Turno"
    shift_signature = f"{date_tag}_{shift_name.replace(' ', '_')}_{bucket_minutes}min"
    now_iso = datetime.now().isoformat()

    shift_instance_id = shift.get("shift_instance_id")
    production_program_id = shift.get("production_program_id")

    speed_logger.info(f"Archiving speed buckets in SQLite. Signature: {shift_signature}")
    sqlite_repo.delete_speed_bucket_history_by_signature(shift_signature, bucket_minutes)
    sqlite_repo.insert_speed_bucket_history_batch(
        items=items,
        shift_signature=shift_signature,
        date_tag=date_tag,
        shift_name=shift_name,
        bucket_minutes=bucket_minutes,
        now_iso=now_iso,
        shift_instance_id=shift_instance_id,
        production_program_id=production_program_id
    )
    product_mix = result.get("product_mix") or []
    sqlite_repo.delete_speed_shift_product_history_by_signature(shift_signature)
    sqlite_repo.insert_speed_shift_product_history(shift_signature, date_tag, shift_name, product_mix, now_iso)

    # 22. Ingesta paralela a PostgreSQL (solo si bucket_minutes es permitido)
    try:
        # 11. Resolver el id_turno PostgreSQL correspondiente
        shift_start_str = shift.get("start")
        id_turno_pg = None
        if shift_start_str and shift_name:
            dt_start = datetime.fromisoformat(shift_start_str)
            fecha_turno = dt_start.date()
            pg_turno = pg_turno_repo.get_turno_by_fecha_y_nombre(fecha_turno, shift_name)
            if pg_turno:
                id_turno_pg = pg_turno.get("id_turno")

        if id_turno_pg:
            # 12. Listar programas PostgreSQL del turno
            pg_programs = pg_prog_repo.list_programas_by_turno(id_turno_pg)
            # 18. Obtener muestras PLC de PostgreSQL para el cálculo de segundos operando/detenido
            muestras_plc = pg_speed_repo.get_muestras_for_turno_speed(id_turno_pg)
            
            pg_rows = []
            for item in items:
                bk_start_str = item.get("bucket_start")
                bk_end_str = item.get("bucket_end")
                if not bk_start_str or not bk_end_str:
                    continue
                bk_start = datetime.fromisoformat(bk_start_str)
                bk_end = datetime.fromisoformat(bk_end_str)
                
                # 13. Mapear cada bucket al programa correspondiente por mayor intersección
                pg_prog = find_pg_program_with_max_overlap(pg_programs, bk_start, bk_end)
                if pg_prog:
                    id_programa = pg_prog.get("id_programa")
                    # 16. Usar potencial_lpm histórico del programa PostgreSQL
                    pot_lpm = float(pg_prog.get("potencial_lpm") or 0.0)
                    
                    real_lpm = float(item.get("real_lpm") or 0.0)
                    
                    # 17. Calcular cumplimiento_pct
                    cumplimiento_pct = (real_lpm / pot_lpm * 100.0) if pot_lpm > 0.0 else 0.0
                    
                    # 18, 20, 21. Calcular segundos_operando y segundos_detenido
                    segundos_operando = 0.0
                    segundos_detenido = 0.0
                    
                    bk_start_naive = bk_start.replace(tzinfo=None) if bk_start.tzinfo else bk_start
                    bk_end_naive = bk_end.replace(tzinfo=None) if bk_end.tzinfo else bk_end
                    
                    for m in muestras_plc:
                        fh_raw = m.get("fecha_hora")
                        fh = datetime.fromisoformat(fh_raw) if isinstance(fh_raw, str) else fh_raw
                        fh_naive = fh.replace(tzinfo=None) if fh.tzinfo else fh
                        
                        if bk_start_naive <= fh_naive < bk_end_naive:
                            seg = float(m.get("segundos_desde_muestra_anterior") or 0.0)
                            
                            is_operating = bool(m.get("linea_corriendo") or (m.get("delta_lugs_total") or 0) > 0)
                            is_stopped = bool(m.get("linea_detenida") or (m.get("delta_lugs_total") or 0) == 0)
                            
                            if is_operating:
                                segundos_operando += seg
                            elif is_stopped:
                                segundos_detenido += seg
                            else:
                                segundos_detenido += seg
                    
                    lugs_tot = int(item.get("bmr_pieces_count", 0))
                    lugs_llen = int(item.get("bmw_pieces_count", 0))
                    lugs_vac = max(0, lugs_tot - lugs_llen)
                    
                    pg_rows.append({
                        "id_turno": id_turno_pg,
                        "id_programa": id_programa,
                        "bucket_minutos": bucket_minutes,
                        "fecha_inicio": bk_start,
                        "fecha_fin": bk_end,
                        "lugs_total": lugs_tot,
                        "lugs_llenos": lugs_llen,
                        "lugs_vacios": lugs_vac,
                        "lugs_validos": lugs_tot,
                        "piezas_detectadas": int(item.get("pieces_count", 0)),
                        "velocidad_real_lpm": real_lpm,
                        "potencial_lpm": pot_lpm,
                        "cumplimiento_pct": cumplimiento_pct,
                        "segundos_operando": int(segundos_operando),
                        "segundos_detenido": int(segundos_detenido),
                        "calidad_calculo": "VALIDO"
                    })
            
            # 7, 8. Ejecutar delete + insert en una transacción atómica PostgreSQL
            pg_conn = get_postgres_conn()
            if pg_conn:
                try:
                    with pg_conn:
                        pg_speed_repo.delete_velocidad_turno_bucket(id_turno_pg, bucket_minutes, conn=pg_conn)
                        pg_speed_repo.insert_velocidad_programa_batch(pg_rows, conn=pg_conn)
                finally:
                    pg_conn.close()
    except Exception as pg_ex:
        # 9. Registrar logger.warning ante fallas PostgreSQL y continuar
        speed_logger.warning("Fallo al archivar serie de velocidad en PostgreSQL (se continúa sin interrumpir SQLite): %s", pg_ex, exc_info=True)

    return {
        "status": "ok",
        "shift_signature": shift_signature,
        "archived_buckets": len(items),
        "archived_products": len(product_mix),
    }

def generate_speed_csv_stream(bucket_minutes: int, fecha: str = None) -> str:
    result = compute_speed_buckets_for_shift(bucket_minutes, fecha=fecha)
    items = result.get("items") or []
    
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "bucket_start", "bucket_end", "label",
        "program_id", "program_name",
        "escuadria_cepilladora", "escuadria_sorter",
        "real_lpm", "potential_lpm", "cumplimiento_percent",
        "pieces_count", "expected_pieces",
        "bmw_pieces_count", "bmr_pieces_count", "lug_fill_percent",
        "top_product_id", "top_product_name",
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
            row.get("bmw_pieces_count", 0),
            row.get("bmr_pieces_count", 0),
            row.get("lug_fill_percent", 0),
            row.get("top_product_id", ""),
            row.get("top_product_name", ""),
        ])
    return "\ufeff" + buf.getvalue()

def get_speed_series_from_postgres(id_turno_pg: str, bucket_minutes: int) -> Optional[dict]:
    """
    Intenta recuperar los buckets de velocidad precalculados para un turno desde PostgreSQL.
    Formatea la respuesta para que sea 100% compatible con el frontend.
    """
    try:
        pg_buckets = pg_speed_repo.get_velocidad_turno(id_turno_pg, bucket_minutes)
        if not pg_buckets:
            return None
            
        # Obtener los programas detallados del turno para enriquecer escuadrias/productos
        pg_progs = pg_prog_repo.get_programas_detalle_by_turno(id_turno_pg)
        prog_lookup = {p["id_programa"]: p for p in pg_progs}
        
        items = []
        for row in pg_buckets:
            pid = row.get("id_programa")
            prog_details = prog_lookup.get(pid) or {}
            
            # Formatear la hora
            bk_start_str = row.get("fecha_inicio")
            bk_end_str = row.get("fecha_fin")
            
            if isinstance(bk_start_str, str):
                dt_start = datetime.fromisoformat(bk_start_str)
            else:
                dt_start = bk_start_str
            label = dt_start.strftime("%H:%M") if dt_start else ""
            
            lugs_tot = int(row.get("lugs_total") or 0)
            lugs_llen = int(row.get("lugs_llenos") or 0)
            lug_fill = (lugs_llen / lugs_tot * 100.0) if lugs_tot > 0 else 0.0
            
            items.append({
                "bucket_start": bk_start_str.isoformat() if isinstance(bk_start_str, datetime) else bk_start_str,
                "bucket_end": bk_end_str.isoformat() if isinstance(bk_end_str, datetime) else bk_end_str,
                "label": label,
                "program_id": pid,
                "program_name": f"Prog {row.get('orden_programa')}" if row.get("orden_programa") is not None else "Programa",
                "escuadria_cepilladora": prog_details.get("escuadria_cepilladora"),
                "escuadria_sorter": prog_details.get("escuadria_sorter"),
                "real_lpm_base": float(row.get("velocidad_real_lpm") or 0.0),
                "real_lpm": float(row.get("velocidad_real_lpm") or 0.0),
                "potential_lpm": float(row.get("potencial_lpm") or 0.0),
                "speed_programmed": float(row.get("potencial_lpm") or 0.0),
                "cumplimiento_percent": float(row.get("cumplimiento_pct") or 0.0),
                "pieces_count": int(row.get("piezas_detectadas") or 0),
                "feed_missing_pieces": 0.0,
                "expected_pieces": round(float(row.get("potencial_lpm") or 0.0) * bucket_minutes, 1),
                "bmw_pieces_count": lugs_llen,
                "bmr_pieces_count": lugs_tot,
                "lug_fill_percent": round(lug_fill, 2),
                "mongo_pieces_count": int(row.get("piezas_detectadas") or 0),
                "top_product_id": "",
                "top_product_name": ""
            })
            
        total_pieces = sum(b["pieces_count"] for b in items)
        total_bmw = sum(b["bmw_pieces_count"] for b in items)
        total_bmr = sum(b["bmr_pieces_count"] for b in items)
        total_expected = sum(b["expected_pieces"] for b in items)
        
        real_values = [b["real_lpm"] for b in items if b["real_lpm"] > 0]
        pot_values = [b["potential_lpm"] for b in items if b["potential_lpm"] > 0]
        
        real_avg = round(sum(real_values) / len(real_values), 2) if real_values else 0.0
        pot_avg = round(sum(pot_values) / len(pot_values), 2) if pot_values else 0.0
        global_cumpl = round((real_avg / pot_avg * 100.0), 2) if pot_avg > 0 else 0.0
        global_lug_fill = round((total_bmw / total_bmr * 100.0), 2) if total_bmr > 0 else 0.0
        
        # Obtener turno info de PostgreSQL
        pg_turno = pg_turno_repo.get_turno_by_id(id_turno_pg)
        
        # Calculate and attach per-program KPIs and global summary weighted by minutos_programa_maquina_base
        import services.turno_programa_service as turno_srv
        programas_kpis = []
        # 4. Global Summary & Program KPIs
        try:
            import services.turno_programa_service as turno_srv
            programas_kpis = turno_srv.obtener_programas_con_kpis(str(id_turno_pg))
            
            # Recalculate dynamic KPIs using the items (buckets) to ensure accuracy
            if programas_kpis and items:
                from collections import defaultdict
                prog_buckets = defaultdict(list)
                for b in items:
                    prog_buckets[str(b.get("program_id"))].append(b)
                    
                for p in programas_kpis:
                    pid = str(p.get("id_programa"))
                    bs = prog_buckets.get(pid, [])
                    
                    minutos_base = len(bs) * bucket_minutes
                    minutos_operativo = 0.0
                    minutos_detenido = 0.0
                    lugs_total = 0
                    lugs_llenos = 0
                    sum_vel_real_ponderada = 0.0
                    
                    for b in bs:
                        # Si viene de Postgres, podría tener segundos_operando. Sino, lo aproximamos.
                        seg_op = b.get("segundos_operando")
                        seg_det = b.get("segundos_detenido")
                        lugs_tot = int(b.get("bmr_pieces_count", 0))
                        lugs_llen = int(b.get("bmw_pieces_count", 0))
                        vel_real = float(b.get("real_lpm", 0))
                        pieces = int(b.get("pieces_count", 0))
                        
                        if seg_op is not None and seg_det is not None:
                            min_op = float(seg_op) / 60.0
                            min_det = float(seg_det) / 60.0
                            minutos_operativo += min_op
                            minutos_detenido += min_det
                        else:
                            if pieces > 0 or vel_real > 0 or lugs_tot > 0:
                                minutos_operativo += bucket_minutes
                            else:
                                minutos_detenido += bucket_minutes
                            
                        lugs_total += lugs_tot
                        lugs_llenos += lugs_llen
                        sum_vel_real_ponderada += vel_real * bucket_minutes
                        
                    p["minutos_programa_maquina_base"] = round(minutos_base, 2)
                    p["minutos_operativo_programa"] = round(minutos_operativo, 2)
                    p["minutos_detenido_programa"] = round(minutos_detenido, 2)
                    p["lugs_total_programa"] = lugs_total
                    p["lugs_llenos_programa"] = lugs_llenos
                    
                    if minutos_base > 0:
                        p["velocidad_real_limpia_lpm"] = round(sum_vel_real_ponderada / minutos_base, 2)
                        p["disponibilidad_programa_percent"] = round((minutos_operativo / minutos_base) * 100.0, 2)
            
            global_summary = None
            if programas_kpis:
                global_summary = turno_srv.calcular_kpis_globales_ponderados(programas_kpis)
                
        except Exception as kpi_err:
            speed_logger.warning("Error al calcular KPIs globales/programas en get_speed_series_from_postgres: %s", kpi_err)
            programas_kpis = []
            global_summary = None
        
        # Product mix dinámico
        product_mix = []
        try:
            if mongo.db is not None:
                sh_start = datetime.fromisoformat(items[0]["bucket_start"]) if isinstance(items[0]["bucket_start"], str) else items[0]["bucket_start"]
                sh_end = datetime.fromisoformat(items[-1]["bucket_end"]) if isinstance(items[-1]["bucket_end"], str) else items[-1]["bucket_end"]
                utc_start = sh_start + timedelta(hours=UTC_OFFSET_HOURS)
                utc_end = sh_end + timedelta(hours=UTC_OFFSET_HOURS)
                product_mix = _compute_shift_product_mix(utc_start, utc_end)
        except Exception:
            pass
            
        top_product = product_mix[0] if product_mix else {}
        
        return {
            "shift": {
                "name": pg_turno.get("turno") if pg_turno else "Turno",
                "start": pg_turno.get("hora_inicio") if pg_turno else items[0]["bucket_start"],
                "end": pg_turno.get("hora_fin") if pg_turno else items[-1]["bucket_end"],
                "effective_end": items[-1]["bucket_end"],
                "shift_instance_id": id_turno_pg,
                "production_program_id": None,
                "source": "postgres",
            },
            "summary": {
                "real_lpm_avg": real_avg,
                "potential_lpm_avg": pot_avg,
                "speed_programmed_avg": pot_avg,
                "cumplimiento_percent": global_cumpl,
                "pieces_total": total_pieces,
                "expected_total": round(total_expected, 1),
                "bmw_pieces_total": int(total_bmw),
                "bmr_pieces_total": int(total_bmr),
                "lug_fill_percent": global_lug_fill,
                "top_product_id": top_product.get("product_id") or "",
                "top_product_name": top_product.get("product_name") or "",
            },
            "global_summary": global_summary,
            "programas_kpis": programas_kpis,
            "items": items,
            "product_mix": product_mix,
            "lug_counter": {
                "source": "postgres_velocidad_programa",
                "snapshots_count": len(items),
            },
            "degraded_mode": False,
        }
    except Exception as e:
        speed_logger.warning("Error al formatear serie desde PostgreSQL: %s", e, exc_info=True)
        return None

def get_speed_series_by_program_from_postgres(id_programa: str, bucket_minutes: int) -> Optional[dict]:
    """
    Recupera los buckets de velocidad precalculados para un programa específico desde PostgreSQL.
    """
    try:
        pg_buckets = pg_speed_repo.get_velocidad_programa(id_programa, bucket_minutes)
        if not pg_buckets:
            return None
            
        # Obtener los detalles del programa
        prog_details = pg_prog_repo.get_programa_by_id(id_programa)
        if not prog_details:
            return None
            
        items = []
        for row in pg_buckets:
            # Formatear la hora
            bk_start_str = row.get("fecha_inicio")
            bk_end_str = row.get("fecha_fin")
            
            if isinstance(bk_start_str, str):
                dt_start = datetime.fromisoformat(bk_start_str)
            else:
                dt_start = bk_start_str
            label = dt_start.strftime("%H:%M") if dt_start else ""
            
            lugs_tot = int(row.get("lugs_total") or 0)
            lugs_llen = int(row.get("lugs_llenos") or 0)
            lug_fill = (lugs_llen / lugs_tot * 100.0) if lugs_tot > 0 else 0.0
            
            items.append({
                "bucket_start": bk_start_str.isoformat() if isinstance(bk_start_str, datetime) else bk_start_str,
                "bucket_end": bk_end_str.isoformat() if isinstance(bk_end_str, datetime) else bk_end_str,
                "label": label,
                "program_id": id_programa,
                "program_name": f"Prog {row.get('orden_programa')}" if row.get("orden_programa") is not None else "Programa",
                "escuadria_cepilladora": prog_details.get("escuadria_cepilladora"),
                "escuadria_sorter": prog_details.get("escuadria_sorter"),
                "real_lpm_base": float(row.get("velocidad_real_lpm") or 0.0),
                "real_lpm": float(row.get("velocidad_real_lpm") or 0.0),
                "potential_lpm": float(row.get("potencial_lpm") or 0.0),
                "speed_programmed": float(row.get("potencial_lpm") or 0.0),
                "cumplimiento_percent": float(row.get("cumplimiento_pct") or 0.0),
                "pieces_count": int(row.get("piezas_detectadas") or 0),
                "feed_missing_pieces": 0.0,
                "expected_pieces": round(float(row.get("potencial_lpm") or 0.0) * bucket_minutes, 1),
                "bmw_pieces_count": lugs_llen,
                "bmr_pieces_count": lugs_tot,
                "lug_fill_percent": round(lug_fill, 2),
                "mongo_pieces_count": int(row.get("piezas_detectadas") or 0),
                "top_product_id": "",
                "top_product_name": ""
            })
            
        total_pieces = sum(b["pieces_count"] for b in items)
        total_bmw = sum(b["bmw_pieces_count"] for b in items)
        total_bmr = sum(b["bmr_pieces_count"] for b in items)
        total_expected = sum(b["expected_pieces"] for b in items)
        
        real_values = [b["real_lpm"] for b in items if b["real_lpm"] > 0]
        pot_values = [b["potential_lpm"] for b in items if b["potential_lpm"] > 0]
        
        real_avg = round(sum(real_values) / len(real_values), 2) if real_values else 0.0
        pot_avg = round(sum(pot_values) / len(pot_values), 2) if pot_values else 0.0
        global_cumpl = round((real_avg / pot_avg * 100.0), 2) if pot_avg > 0 else 0.0
        global_lug_fill = round((total_bmw / total_bmr * 100.0), 2) if total_bmr > 0 else 0.0
        
        return {
            "program": {
                "id_programa": id_programa,
                "id_turno": prog_details.get("id_turno"),
                "tipo": prog_details.get("tipo"),
                "estado": prog_details.get("estado"),
            },
            "summary": {
                "real_lpm_avg": real_avg,
                "potential_lpm_avg": pot_avg,
                "speed_programmed_avg": pot_avg,
                "cumplimiento_percent": global_cumpl,
                "pieces_total": total_pieces,
                "expected_total": round(total_expected, 1),
                "bmw_pieces_total": int(total_bmw),
                "bmr_pieces_total": int(total_bmr),
                "lug_fill_percent": global_lug_fill,
            },
            "items": items,
        }
    except Exception as e:
        speed_logger.warning("Error al formatear serie de programa desde PostgreSQL: %s", e, exc_info=True)
        return None

