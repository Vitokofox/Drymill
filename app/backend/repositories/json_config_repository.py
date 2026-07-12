import os
import json
from typing import Dict, Any, List, Optional
from core.config import (
    SHIFT_CONFIG_FILE,
    STAFF_CONFIG_FILE,
    SHIFT_PRESETS_FILE,
    KPI_MODEL_FILE,
    CONSUMO_PROGRAMA_FILE,
    FO_RESTRICCIONES_CONFIG_FILE,
    VELOCIDADES_LUGLOADER_FILE_RUNTIME,
    VELOCIDADES_LUGLOADER_FILE_RESOURCE,
)
from core.logging import logger

# ----------------- Shift Config -----------------
def load_shift_config() -> Optional[Dict[str, Any]]:
    if not os.path.exists(SHIFT_CONFIG_FILE):
        return None
    try:
        with open(SHIFT_CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"Failed to load shift config JSON: {e}", exc_info=True)
        return None

def save_shift_config(data: Dict[str, Any]) -> None:
    try:
        with open(SHIFT_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save shift config JSON: {e}", exc_info=True)
        raise

# ----------------- Staff Config -----------------
def load_staff_config() -> Dict[str, Any]:
    default_data = {"supervisores": [], "operadores": []}
    if not os.path.exists(STAFF_CONFIG_FILE):
        return default_data
    try:
        with open(STAFF_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return default_data
        supervisors = data.get("supervisores", [])
        operators = data.get("operadores", [])
        if not isinstance(supervisors, list):
            supervisors = []
        if not isinstance(operators, list):
            operators = []
        return {
            "supervisores": sorted({str(v).strip() for v in supervisors if str(v).strip()}),
            "operadores": sorted({str(v).strip() for v in operators if str(v).strip()}),
        }
    except Exception as e:
        logger.error(f"Failed to load staff config JSON: {e}", exc_info=True)
        return default_data

def save_staff_config(data: Dict[str, Any]) -> None:
    try:
        clean_data = {
            "supervisores": sorted({str(v).strip() for v in data.get("supervisores", []) if str(v).strip()}),
            "operadores": sorted({str(v).strip() for v in data.get("operadores", []) if str(v).strip()}),
        }
        with open(STAFF_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(clean_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save staff config JSON: {e}", exc_info=True)
        raise

# ----------------- Shift Presets -----------------
def load_shift_presets_raw() -> Dict[str, Any]:
    if not os.path.exists(SHIFT_PRESETS_FILE):
        return {}
    try:
        with open(SHIFT_PRESETS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.error(f"Failed to load raw shift presets: {e}", exc_info=True)
        return {}

def save_shift_presets(presets: Dict[str, Any]) -> None:
    try:
        clean = {}
        for name, data in presets.items():
            if not isinstance(name, str) or not isinstance(data, dict):
                continue
            clean[name] = {
                "inicio": str(data.get("inicio", "")).strip(),
                "termino": str(data.get("termino", "")).strip(),
                "colacion": str(data.get("colacion", "")).strip(),
                "line_fill_green_percent": float(data.get("line_fill_green_percent", 95.0)),
                "line_fill_amber_percent": float(data.get("line_fill_amber_percent", 80.0)),
            }
        with open(SHIFT_PRESETS_FILE, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save shift presets: {e}", exc_info=True)
        raise

# ----------------- Consumo Programa -----------------
def load_consumo_program_raw() -> Dict[str, Any]:
    if not os.path.exists(CONSUMO_PROGRAMA_FILE):
        return {}
    try:
        with open(CONSUMO_PROGRAMA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.error(f"Failed to load raw consumo program: {e}", exc_info=True)
        return {}

def save_consumo_program(data: Dict[str, Any]) -> None:
    try:
        with open(CONSUMO_PROGRAMA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save consumo program: {e}", exc_info=True)
        raise

# ----------------- KPI Model -----------------
def load_kpi_model_raw() -> Optional[Dict[str, Any]]:
    if not os.path.exists(KPI_MODEL_FILE):
        return None
    try:
        with open(KPI_MODEL_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else None
    except Exception as e:
        logger.error(f"Failed to load raw KPI model: {e}", exc_info=True)
        return None

def save_kpi_model(data: Dict[str, Any]) -> None:
    try:
        with open(KPI_MODEL_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save KPI model: {e}", exc_info=True)
        raise

# ----------------- FO Restricciones -----------------
def load_fo_restricciones_raw() -> Optional[Dict[str, Any]]:
    if not os.path.exists(FO_RESTRICCIONES_CONFIG_FILE):
        return None
    try:
        with open(FO_RESTRICCIONES_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else None
    except Exception as e:
        logger.error(f"Failed to load FO restricciones config: {e}", exc_info=True)
        return None

def save_fo_restricciones(data: Dict[str, Any]) -> None:
    try:
        with open(FO_RESTRICCIONES_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save FO restricciones config: {e}", exc_info=True)
        raise

# ----------------- Lugloader Speed JSON -----------------
def load_velocidades_lugloader_raw() -> Optional[Dict[str, Any]]:
    candidates = [
        VELOCIDADES_LUGLOADER_FILE_RUNTIME,
        VELOCIDADES_LUGLOADER_FILE_RESOURCE,
    ]
    for path in candidates:
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return {"data": data, "file_path": path}
            except Exception as e:
                logger.error(f"Failed to load velocidades Lugloader from {path}: {e}", exc_info=True)
    return None
