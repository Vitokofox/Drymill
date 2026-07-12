from typing import Dict, Any, List, Optional
import repositories.json_config_repository as json_repo
import industrial.sensors as sensors_ind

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

    model["lug_loader_lpm"] = sensors_ind.safe_float(raw.get("lug_loader_lpm") or model["lug_loader_lpm"])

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
                "share_percent": sensors_ind.safe_float(m.get("share_percent")),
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
            key = sensors_ind.normalize_escuadria_key(*sensors_ind.parse_escuadria_key_dims(k)) or str(k).strip().lower().replace(" ", "")
            if not key:
                continue
            fv = sensors_ind.safe_float(v)
            if fv > 0:
                clean_ppl[key] = fv
        if clean_ppl:
            model["product_potential_lpm"] = clean_ppl

    model["programs_by_machine"] = {
        str(k).strip().lower().replace(" ", ""): str(v).strip().lower().replace(" ", "")
        for k, v in (model.get("programs_by_machine") or {}).items()
    }
    model["product_potential_lpm"] = {
        str(k).strip().lower().replace(" ", ""): sensors_ind.safe_float(v)
        for k, v in (model.get("product_potential_lpm") or {}).items()
        if sensors_ind.safe_float(v) > 0
    }

    return model

def load_kpi_model() -> dict:
    loaded = json_repo.load_kpi_model_raw()
    if loaded is None:
        return default_kpi_model()
    return normalize_kpi_model(loaded)

def save_kpi_model(model: dict) -> None:
    normalized = normalize_kpi_model(model)
    json_repo.save_kpi_model(normalized)

def calc_machine_mix_target(model: dict, fallback_target_lpm: float, escuadria_table: dict) -> dict:
    machines = model.get("machines") or []
    if not machines:
        return {
            "valid": False,
            "target_lpm": max(1.0, sensors_ind.safe_float(fallback_target_lpm)),
            "mix_lpm": 0.0,
            "lug_loader_lpm": sensors_ind.safe_float(model.get("lug_loader_lpm")),
            "rows": [],
            "expected_yield_percent": None,
        }

    total_share = sum(max(0.0, sensors_ind.safe_float(m.get("share_percent"))) for m in machines)
    if total_share <= 0:
        return {
            "valid": False,
            "target_lpm": max(1.0, sensors_ind.safe_float(fallback_target_lpm)),
            "mix_lpm": 0.0,
            "lug_loader_lpm": sensors_ind.safe_float(model.get("lug_loader_lpm")),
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
        m_name = str(m_name_raw).strip().lower().replace(" ", "")
        share_pct_raw = max(0.0, sensors_ind.safe_float(m.get("share_percent")))
        share_ratio = share_pct_raw / total_share

        program_key = str(progs.get(m_name) or m.get("default_program")).strip().lower().replace(" ", "")
        product_lpm = sensors_ind.safe_float(pot_map.get(program_key))
        source = "modelo"
        if product_lpm <= 0:
            product_lpm, source = sensors_ind.calc_potential_lpm_for_escuadria(program_key, escuadria_table, fallback_target_lpm)
            source = f"{source}_fallback"

        weighted_lpm = product_lpm * share_ratio
        mix_lpm += weighted_lpm

        in_key = str(m.get("input_escuadria") or "").strip().lower().replace(" ", "")
        out_key = str(m.get("output_escuadria") or program_key).strip().lower().replace(" ", "")
        in_t, in_w = sensors_ind.parse_escuadria_key_dims(in_key)
        out_t, out_w = sensors_ind.parse_escuadria_key_dims(out_key)
        
        in_area = (in_t * in_w) if in_t and in_w else 0.0
        out_area = (out_t * out_w) if out_t and out_w else 0.0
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

    lug_loader_lpm = sensors_ind.safe_float(model.get("lug_loader_lpm"))
    target_lpm = mix_lpm
    if lug_loader_lpm > 0:
        target_lpm = min(target_lpm, lug_loader_lpm)

    return {
        "valid": True,
        "target_lpm": max(1.0, sensors_ind.safe_float(target_lpm)),
        "mix_lpm": round(mix_lpm, 3),
        "lug_loader_lpm": round(lug_loader_lpm, 3),
        "rows": rows,
        "expected_yield_percent": round(expected_yield_ratio * 100.0, 3) if has_yield else None,
    }

def build_local_ranges_for_program_day(base_day: datetime, inicio: str, termino: str):
    from datetime import datetime, timedelta
    import services.shift_service as shift_srv
    
    start_min = shift_srv.hhmm_to_minutes(inicio)
    end_min = shift_srv.hhmm_to_minutes(termino)
    if start_min is None or end_min is None:
        return []

    day_start = datetime(base_day.year, base_day.month, base_day.day)
    if end_min > start_min:
        return [(
            day_start + timedelta(minutes=start_min),
            day_start + timedelta(minutes=end_min),
        )]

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
    return []

def is_hhmm_in_range(hhmm_value: str, inicio: str, termino: str) -> bool:
    import services.shift_service as shift_srv
    v = shift_srv.hhmm_to_minutes(hhmm_value)
    s = shift_srv.hhmm_to_minutes(inicio)
    e = shift_srv.hhmm_to_minutes(termino)
    if v is None or s is None or e is None:
        return False
    if e > s:
        return s <= v < e
    if e < s:
        return v >= s or v < e
    return False

def compute_consumo_program_kpis_for_day(day_local: datetime, potential_table: dict = None, now_local: datetime = None):
    from datetime import datetime, timedelta
    from core.config import UTC_OFFSET_HOURS
    import core.mongo as mongo
    import services.speed_service as speed_srv
    import services.shift_service as shift_srv
    
    table = potential_table or sensors_ind.load_escuadria_potential_table()
    import services.production_program_service as prod_prog_srv
    program = prod_prog_srv.get_current_program_or_fallback()
    items = [i for i in (program.get("items") or []) if i.get("activo", True)]
    _now_local = now_local or datetime.now()

    rows = []
    total_minutes = 0.0
    total_pieces_run = 0
    total_pieces = 0
    total_rejects = 0
    weighted_target_sum = 0.0
    weighted_real_sum = 0.0

    for item in items:
        item_calc = speed_srv._calc_consumo_item_with_potential(item, table)
        target_ppm = max(0.0, sensors_ind.safe_float(item_calc.get("potencial_mix_lpm")))
        local_ranges = build_local_ranges_for_program_day(day_local, item.get("inicio"), item.get("termino"))

        pieces_total = 0
        rejects = 0
        run_pieces = 0
        minutes = 0.0

        for local_start, local_end in local_ranges:
            if local_end <= local_start:
                continue

            effective_end = min(local_end, _now_local)
            if effective_end <= local_start:
                continue

            minutes += max(0.0, (effective_end - local_start).total_seconds() / 60.0)

            utc_start = local_start + timedelta(hours=UTC_OFFSET_HOURS)
            utc_end = effective_end + timedelta(hours=UTC_OFFSET_HOURS)

            if mongo.db is not None:
                try:
                    cursor = mongo.db.datalogger_products.find(
                        {"created_at": {"$gte": utc_start, "$lt": utc_end}},
                        {"_id": 0, "reject": 1, "stop": 1},
                    )
                    for doc in cursor:
                        pieces_total += 1
                        if doc.get("reject") is True:
                            rejects += 1
                        if doc.get("stop") is not True:
                            run_pieces += 1
                except Exception:
                    pass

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
            "target_ppm": sensors_ind.round_lpm(target_ppm),
            "real_ppm": sensors_ind.round_lpm(ppm_real),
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

    # Inline validation to avoid external overlaps
    validation_error = None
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

    return {
        "fecha": day_local.strftime("%Y-%m-%d"),
        "rows": rows,
        "global": {
            "minutes": round(total_minutes, 2),
            "target_ppm": sensors_ind.round_lpm(global_target_ppm),
            "real_ppm": sensors_ind.round_lpm(global_real_ppm),
            "cumplimiento_percent": round(global_cumpl, 2),
            "pieces_total": int(total_pieces),
            "pieces_run": int(total_pieces_run),
            "rejects": int(total_rejects),
            "reject_percent": round((total_rejects / total_pieces * 100.0), 2) if total_pieces > 0 else 0.0,
        },
        "validation_error": validation_error,
        "lugloader_warning": table.get("warning"),
    }
