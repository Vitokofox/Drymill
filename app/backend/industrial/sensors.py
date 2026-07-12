import re
import math
from typing import Dict, Any, Tuple, Optional
from core.config import LINE_MAX_LPM
from core.logging import logger

def safe_float(value, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        if isinstance(value, dict):
            value = value.get("nominal") or value.get("value")
        return float(value)
    except Exception:
        return default

def round_lpm(value) -> float:
    return max(1.0, float(round(safe_float(value))))

def normalize_escuadria_key(thickness_mm, width_mm) -> Optional[str]:
    t = int(round(safe_float(thickness_mm)))
    w = int(round(safe_float(width_mm)))
    if t <= 0 or w <= 0:
        return None
    return f"{t}x{w}"

def extract_escuadria_from_name(name_value) -> Optional[str]:
    """Tries to extract escuadria key from string like 'MOLDURA 45x120 ...'."""
    try:
        txt = str(name_value or "")
        if not txt:
            return None
        match = re.search(r"(\d{2,3})\s*[xX]\s*(\d{2,3})", txt)
        if not match:
            return None
        t_mm = safe_float(match.group(1))
        w_mm = safe_float(match.group(2))
        return normalize_escuadria_key(t_mm, w_mm)
    except Exception:
        return None

def parse_escuadria_key_dims(key: str) -> Tuple[Optional[float], Optional[float]]:
    try:
        txt = str(key or "").lower().replace(" ", "")
        if "x" not in txt:
            return None, None
        a, b = txt.split("x", 1)
        return safe_float(a), safe_float(b)
    except Exception:
        return None, None

def normalize_borde_mm_for_volume(raw_mm) -> float:
    """Operational rule: only consider >100 mm and round to upper foot (305 mm)."""
    value = safe_float(raw_mm)
    if value <= 100:
        return 0.0
    return float(math.ceil(value / 305.0) * 305)

def calc_borde_volume_m3(raw_borde_mm, ancho_mm, espesor_mm) -> float:
    borde_mm = normalize_borde_mm_for_volume(raw_borde_mm)
    if borde_mm <= 0:
        return 0.0
    ancho = safe_float(ancho_mm)
    espesor = safe_float(espesor_mm)
    if ancho <= 0 or espesor <= 0:
        return 0.0
    return round((borde_mm * ancho * espesor) / 1_000_000_000.0, 6)

def extract_length(doc: dict) -> float:
    """Helper to extract length from various MongoDB document formats."""
    try:
        l_obj = doc.get('length')
        if isinstance(l_obj, dict):
            val = l_obj.get('nominal') or l_obj.get('value')
            if val:
                return float(str(val))
            name = l_obj.get('name', '')
            if name and name.replace('.', '').isdigit():
                return float(name)

        l = doc.get('length')
        if isinstance(l, (int, float)):
            return float(l)
            
        ml = doc.get('measured_length')
        if ml is not None:
            return float(str(ml))
            
        s = doc.get('sensors', {})
        ls = s.get('length_sensor', {})
        if isinstance(ls, dict):
            return float(str(ls.get('value', 0)))
            
        return 0.0
    except Exception:
        return 0.0

def extract_product_name(doc: dict, catalog: dict) -> str:
    """Helper to get product name for rendering or history display."""
    try:
        p_obj = doc.get('product', {})
        l_obj = doc.get('length', {})
        p_name = p_obj.get('name')
        l_name = l_obj.get('name')
        
        if p_name and l_name:
            return f"{p_name} {l_name}"
        elif p_name:
            return p_name
        else:
            p_id = str(doc.get('product_id'))
            return catalog.get(p_id, {}).get('name', 'Sin clasificación')
    except Exception:
        return 'Sin clasificación'

def _extract_potential_values_from_payload(raw: dict) -> dict:
    extracted = {}
    values_map = raw.get("values")
    if isinstance(values_map, dict):
        for k, v in values_map.items():
            key = str(k or "").strip().lower().replace(" ", "")
            if not key:
                continue
            try:
                extracted[key] = min(round_lpm(v), round_lpm(LINE_MAX_LPM))
            except Exception:
                continue

    list_candidates = []
    for list_key in ["velocidadddes", "velocidades", "values_list"]:
        rows = raw.get(list_key)
        if isinstance(rows, list):
            list_candidates.append(rows)

    for rows in list_candidates:
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = str(row.get("escuadria") or row.get("key") or "").strip().lower().replace(" ", "")
            if not key:
                continue
            speed_raw = row.get("velocidad_potencial")
            if speed_raw is None:
                speed_raw = row.get("potential_lpm")
            if speed_raw is None:
                speed_raw = row.get("value")
            try:
                extracted[key] = min(round_lpm(speed_raw), round_lpm(LINE_MAX_LPM))
            except Exception:
                continue

    return extracted

def load_potenciales_lugloader_values() -> dict:
    import repositories.json_config_repository as json_repo
    loaded = json_repo.load_velocidades_lugloader_raw()
    if not loaded:
        warning = "No se encontró el archivo velocidades_Lugloader.json. Se aplicará potencial base 140. Agregue el archivo en la carpeta modelo para cálculos más exactos."
        return {"values": {}, "source_file": None, "warning": warning, "source_found": False}

    raw = loaded.get("data") or {}
    source_file = loaded.get("file_path")
    extracted = _extract_potential_values_from_payload(raw)
    if extracted:
        return {"values": extracted, "source_file": source_file, "warning": None, "source_found": True}
        
    warning = "No se pudo leer velocidades_Lugloader.json. Se aplicará potencial base 140. Corrija el archivo en la carpeta modelo para cálculos más exactos."
    return {"values": {}, "source_file": source_file, "warning": warning, "source_found": False}

def load_escuadria_potential_table() -> dict:
    defaults = {
        "base_escuadria": "45x120",
        "base_lpm": 140.0,
        "min_lpm": 1.0,
        "max_lpm": LINE_MAX_LPM,
        "values": {},
        "warning": None,
        "source_file": None,
        "source_found": False,
    }
    loaded = load_potenciales_lugloader_values()
    values = loaded.get("values") or {}
    if not values:
        out = dict(defaults)
        out["warning"] = loaded.get("warning")
        out["source_file"] = loaded.get("source_file")
        out["source_found"] = bool(loaded.get("source_found"))
        return out

    out = dict(defaults)
    out["values"] = values
    out["base_lpm"] = min(round_lpm(out.get("base_lpm") or 140), round_lpm(LINE_MAX_LPM))
    out["max_lpm"] = min(round_lpm(out.get("max_lpm") or LINE_MAX_LPM), round_lpm(LINE_MAX_LPM))
    out["min_lpm"] = min(round_lpm(out.get("min_lpm") or 1), out["max_lpm"])
    out["warning"] = loaded.get("warning")
    out["source_file"] = loaded.get("source_file")
    out["source_found"] = bool(loaded.get("source_found"))
    return out

def nearest_up_potential_for_escuadria(key: str, values: dict, min_lpm: float, max_lpm: float):
    req_t, req_w = parse_escuadria_key_dims(key)
    req_t = safe_float(req_t)
    req_w = safe_float(req_w)
    if req_t <= 0 or req_w <= 0:
        return None, "fallback"

    parsed = []
    for esc_key, pot in (values or {}).items():
        t, w = parse_escuadria_key_dims(esc_key)
        t = safe_float(t)
        w = safe_float(w)
        if t <= 0 or w <= 0:
            continue
        parsed.append((esc_key, t, w, safe_float(pot)))

    if not parsed:
        return None, "fallback"

    upper_rect = [item for item in parsed if item[1] >= req_t and item[2] >= req_w]
    if upper_rect:
        selected = min(
            upper_rect,
            key=lambda item: ((item[1] - req_t) + (item[2] - req_w), abs((item[1] * item[2]) - (req_t * req_w)))
        )
        return max(min_lpm, min(max_lpm, round_lpm(selected[3]))), "tabla_cercana_arriba"

    req_area = req_t * req_w
    upper_area = [item for item in parsed if (item[1] * item[2]) >= req_area]
    if upper_area:
        selected = min(upper_area, key=lambda item: ((item[1] * item[2]) - req_area, abs(item[1] - req_t) + abs(item[2] - req_w)))
        return max(min_lpm, min(max_lpm, round_lpm(selected[3]))), "tabla_area_arriba"

    selected = max(parsed, key=lambda item: item[1] * item[2])
    return max(min_lpm, min(max_lpm, round_lpm(selected[3]))), "tabla_maxima"

def calc_potential_lpm_for_escuadria(escuadria_key: str, table: dict, base_target_lpm: float):
    if not escuadria_key:
        return min(round_lpm(base_target_lpm), round_lpm(LINE_MAX_LPM)), "fallback"

    key = str(escuadria_key).strip().lower().replace(" ", "")
    min_lpm = round_lpm(table.get("min_lpm") or 80)
    max_lpm = min(round_lpm(table.get("max_lpm") or LINE_MAX_LPM), round_lpm(LINE_MAX_LPM))
    min_lpm = min(min_lpm, max_lpm)
    values = table.get("values") or {}
    if key in values:
        value = round_lpm(values.get(key))
        return max(min_lpm, min(max_lpm, value)), "tabla"

    closest, source = nearest_up_potential_for_escuadria(key, values, min_lpm, max_lpm)
    if closest is not None:
        return round_lpm(closest), source

    return min(round_lpm(base_target_lpm), max_lpm), "fallback"

# Sensor maps parsed from display_index_source.html
grade_map = {}
hum_map = {}

def load_sensor_mappings():
    global grade_map, hum_map
    try:
        import os
        import json
        from bs4 import BeautifulSoup
        from core.config import RESOURCE_ROOT
        
        path = os.path.join(RESOURCE_ROOT, "data", "display_index_source.html")
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                soup = BeautifulSoup(f.read(), 'html.parser')
                react_div = soup.find('div', {'data-react-class':'Historic'})
                if react_div:
                    props = json.loads(react_div['data-react-props'])
                    sensors = props.get('sensors', {})
                    grade_map.clear()
                    grade_map.update({str(g.get('mark_id')): g.get('name') for g in sensors.get('grades', []) if 'mark_id' in g})
                    hum_map.clear()
                    hum_map.update({str(h.get('mark_id')): h.get('name') for h in sensors.get('humiditys', []) if 'mark_id' in h})
                    logger.info(f"[META] SENSOR MAPPINGS LOADED: {len(grade_map)} grades, {len(hum_map)} humidities.")
        else:
            logger.warning(f"[META] Warning: {path} not found.")
    except Exception as e:
        logger.error(f"[META] Error loading mappings: {e}", exc_info=True)

# Run initial load on import
load_sensor_mappings()

def round_despunte_value(val_mm) -> float:
    """
    Aplica la regla de redondeo de negocio para despunte:
    - despunte <= 100 mm -> 0 mm
    - 100 mm < despunte <= 305 mm -> 305 mm
    - 305 mm < despunte < 610 mm -> 610 mm
    - despunte >= 610 mm -> 915 mm
    """
    val = safe_float(val_mm)
    if val <= 100.0:
        return 0.0
    elif val <= 305.0:
        return 305.0
    elif val < 610.0:
        return 610.0
    else:
        return 915.0



