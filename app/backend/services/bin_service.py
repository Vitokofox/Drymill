from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from core.config import UTC_OFFSET_HOURS
from core.logging import logger
import core.mongo as mongo
import repositories.mongo_repository as mongo_repo
import industrial.sensors as sensors_ind
import services.shift_service as shift_srv
import services.simulation_service as sim_srv

def get_bins_summary(start: str, end: str, force_live: bool = False) -> dict:
    start_dt = shift_srv.parse_iso_or_none(start)
    end_dt = shift_srv.parse_iso_or_none(end)
    if start_dt is None or end_dt is None:
        return {"error": "Invalid start/end datetime format"}
    if start_dt > end_dt:
        return {"error": "start must be <= end"}

    if not force_live:
        import repositories.sqlite_repository as sqlite_repo
        import services.report_service as report_srv
        shift = sqlite_repo.get_closed_shift_by_range(start, end)
        if shift:
            indicators = sqlite_repo.get_indicadores_shift_history_by_signature(shift["shift_signature"])
            if indicators:
                payload = report_srv.rebuild_shift_cache_if_needed(shift, indicators)
                if payload and payload.get("bins_cache"):
                    cache_status = payload.get("cache_status", "complete")
                    cached_data = payload["bins_cache"]
                    if isinstance(cached_data, dict):
                        cached_data = dict(cached_data)  # shallow copy
                        cached_data["source"] = "cache"
                        cached_data["cache"] = {
                            "status": cache_status,
                            "shift_signature": shift["shift_signature"],
                            "jornada": shift.get("jornada"),
                            "archived_at": payload.get("archivedAt")
                        }
                        return cached_data
            
            # If MongoDB is offline and no cache is available:
            if not mongo_repo.is_db_available() or mongo_repo.get_demo_mode():
                return {
                    "error": "Database unavailable",
                    "source": "offline_no_db",
                    "cache": {"status": "missing", "shift_signature": shift["shift_signature"]},
                    "bins": [],
                    "total_volume_m3": 0.0,
                    "period": {"start": start, "end": end}
                }

    if not mongo_repo.is_db_available():
        return {"error": "Database unavailable"}

    if mongo_repo.get_demo_mode():
        return {
            "bins": [
                {"bin_id": "1", "pieces": 450, "volume_m3": 12.45, "percent": 15.2, "products_breakdown": [{"name": "CHINA 45x175 COL 3660", "cant": 320}, {"name": "CHINA 45x175 COL 3350", "cant": 130}]},
                {"bin_id": "2", "pieces": 820, "volume_m3": 24.12, "percent": 29.5, "products_breakdown": [{"name": "CHINA 45x175 COL 4270", "cant": 440}, {"name": "CHINA 45x175 COL 3660", "cant": 380}]},
                {"bin_id": "3", "pieces": 310, "volume_m3": 8.56, "percent": 10.4, "products_breakdown": [{"name": "CHINA 45x175 COL 3050", "cant": 310}]},
                {"bin_id": "7", "pieces": 1100, "volume_m3": 31.25, "percent": 38.1, "products_breakdown": [{"name": "CHINA 45x175 COL 3660", "cant": 530}, {"name": "CHINA 45x175 COL 3960", "cant": 570}]},
                {"bin_id": "SIN BIN", "pieces": 210, "volume_m3": 5.48, "percent": 6.7, "products_breakdown": [{"name": "Sin clasificar", "cant": 210}]}
            ],
            "total_volume_m3": 81.86,
            "period": {"start": start, "end": end},
            "source": "live",
            "cache": None
        }

    s_dt = start_dt + timedelta(hours=UTC_OFFSET_HOURS)
    e_dt = end_dt + timedelta(hours=UTC_OFFSET_HOURS)

    # Resolve Catalog
    products_raw = mongo_repo.get_all_products()
    sorts_raw = mongo_repo.get_all_sorts()
    catalog = {str(p['_id']): p for p in products_raw}
    for s in sorts_raw:
        for sp in s.get('products', []):
            pid = str(sp.get('_id'))
            if pid not in catalog:
                catalog[pid] = sp

    query = {
        "created_at": {"$gte": s_dt, "$lte": e_dt},
        "reject": {"$ne": True},
        "bin_id": {"$ne": None}
    }

    bins_data = {}
    total_vol = 0.0
    cursor = mongo_repo.find_datalogger_products(query)
    for doc in cursor:
        bin_id_str = str(doc.get("bin_id"))
        product_name = sensors_ind.extract_product_name(doc, catalog)
        if not product_name:
            product_name = "Sin clasificar"

        sensors = doc.get("sensors") or {}
        p_obj = doc.get("product") or {}
        width = sensors.get("width_sensor", {}).get("value") or p_obj.get("width_nominal") or sensors_ind.safe_float((p_obj.get("width") or {}).get("nominal"))
        thickness = sensors.get("thickness_sensor", {}).get("value") or p_obj.get("thickness_nominal") or sensors_ind.safe_float((p_obj.get("thickness") or {}).get("nominal"))
        length = sensors_ind.extract_length(doc)
        vol = (sensors_ind.safe_float(width) * sensors_ind.safe_float(thickness) * sensors_ind.safe_float(length)) / 1000000000.0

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

    try:
        final_list = sorted(final_list, key=lambda x: int(x['bin_id']) if x['bin_id'].isdigit() else 999)
    except:
        final_list = sorted(final_list, key=lambda x: x['bin_id'])

    return {
        "bins": final_list,
        "total_volume_m3": round(total_vol, 3),
        "period": {"start": start, "end": end},
        "source": "live",
        "cache": None
    }

def get_bins_live() -> dict:
    if not mongo_repo.is_db_available() or mongo_repo.get_demo_mode():
        return sim_srv.get_offline_sim_snapshot().get("bins_live")

    try:
        # Fetch bin statuses
        bins_cursor = mongo.db.bin_statuses.find()
        bins_data = []
        total_vol = 0.0
        
        for b in bins_cursor:
            bin_id = str(b.get("bin_id", "0"))
            products = b.get("products", [])
            sort_info = b.get("sort", {}).get("products", [])
            
            dim_map = {}
            for sp in sort_info:
                try:
                    p_name = sp["product"]["name"]
                    l_name = sp["length"]["name"]
                    full_name = f"{p_name} {l_name}"
                    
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
                
        for data in bins_data:
            data["percent"] = round((data["volume_m3"] / total_vol * 100), 1) if total_vol > 0 else 0
            
        bins_data = sorted(bins_data, key=lambda x: int(x['bin_id']) if x['bin_id'].isdigit() else 999)
        
        return {
            "bins": bins_data,
            "total_volume_m3": round(total_vol, 3),
            "period": {"start": "EN LÍNEA", "end": "AHORA"}
        }
    except Exception as e:
        logger.error(f"Error fetching live bin status: {e}", exc_info=True)
        return sim_srv.get_offline_sim_snapshot().get("bins_live")

def get_program_cut_plan(max_lines: int = 4) -> dict:
    if not mongo_repo.is_db_available():
        return {
            "generated_at": datetime.now().isoformat(),
            "max_lines": max_lines,
            "stacker2": {"bin_id": 33, "status": "Sin datos", "action": "Sin datos disponibles de buzones."},
            "rules": [],
            "lines": [],
            "steps": [],
        }

    safe_lines = 4 if max_lines >= 4 else 3
    runtime_now = datetime.now()
    quiet_window = shift_srv.is_operations_quiet_window(runtime_now)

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
        raw_bins = list(mongo.db.bin_statuses.find())
        if not raw_bins:
            return {
                "generated_at": datetime.now().isoformat(),
                "max_lines": safe_lines,
                "stacker2": {"bin_id": 33, "status": "Sin datos", "action": "Sin datos disponibles de buzones."},
                "rules": [],
                "lines": [],
                "steps": [],
            }

        lines = []
        stacker2_snapshot = None

        for b in raw_bins:
            bin_id = int(sensors_ind.safe_float(b.get("bin_id")))
            fill = round(sensors_ind.safe_float(b.get("fill_percentage")), 1)
            status = str(b.get("status") or "").lower()
            enabled = bool(b.get("enabled", False))

            products_in_bin = b.get("products") or []
            pieces = sum(int(sensors_ind.safe_float(p.get("cant"))) for p in products_in_bin)

            sort_products = ((b.get("sort") or {}).get("products") or [])
            sort_products = [sp for sp in sort_products if isinstance(sp, dict)]
            sort_products = sorted(sort_products, key=lambda sp: sensors_ind.safe_float((sp.get("length") or {}).get("nominal")), reverse=True)
            top_sort = sort_products[0] if sort_products else {}

            prod_obj = top_sort.get("product") or {}
            length_obj = top_sort.get("length") or {}

            grade = (prod_obj.get("grade") or {}).get("name") or "-"
            length_mm = int(round(sensors_ind.safe_float(length_obj.get("nominal") or length_obj.get("value"))))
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

        return {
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
        }
    except Exception as e:
        logger.error(f"Error generating program cut plan: {e}", exc_info=True)
        return {
            "error": str(e)
        }

