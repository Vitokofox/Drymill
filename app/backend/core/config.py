import os
import sys
from datetime import datetime
from dotenv import load_dotenv

# Load .env file if it exists
load_dotenv()

def env_int(name: str, default: int, min_value: int = None, max_value: int = None) -> int:
    try:
        value = int(os.getenv(name, default))
    except (TypeError, ValueError):
        value = default
    if min_value is not None:
        value = max(min_value, value)
    if max_value is not None:
        value = min(max_value, value)
    return value

# Dynamic local timezone offset Chilean summer/winter time
def __calc_utc_offset():
    diff = datetime.utcnow() - datetime.now()
    return round(diff.total_seconds() / 3600)

UTC_OFFSET_HOURS = __calc_utc_offset()
LINE_MAX_LPM = 140.0

from pathlib import Path

# Load .env file if it exists
load_dotenv()

# We need sys to check sys.frozen
import sys

def get_runtime_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    else:
        # app/backend/core/config.py -> 4 levels up is root
        return Path(__file__).resolve().parent.parent.parent.parent

PROJECT_ROOT = str(get_runtime_root())
IS_FROZEN = bool(getattr(sys, "frozen", False))
RESOURCE_ROOT = str(Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)).resolve())
RUNTIME_ROOT = str(get_runtime_root())

# Required directories
CONFIG_DIR = str(Path(RUNTIME_ROOT) / "config")
DATA_DIR = str(Path(RUNTIME_ROOT) / "data")
SQLITE_DIR = str(Path(DATA_DIR) / "sqlite")
FRONTEND_DIR = str(Path(RESOURCE_ROOT) / "app" / "frontend")

SHIFT_CONFIG_FILE = os.path.join(CONFIG_DIR, "shift_config.json")
STAFF_CONFIG_FILE = os.path.join(CONFIG_DIR, "staff_config.json")
SHIFT_PRESETS_FILE = os.path.join(CONFIG_DIR, "shift_presets.json")
ESCUADRIA_POTENTIAL_FILE = os.path.join(CONFIG_DIR, "escuadria_potential.json")
KPI_MODEL_FILE = os.path.join(CONFIG_DIR, "kpi_model.json")
CONSUMO_PROGRAMA_FILE = os.path.join(CONFIG_DIR, "consumo_programa.json")
INDICADORES_HISTORY_DB_FILE = os.path.join(SQLITE_DIR, "indicadores_turnos.sqlite3")
FO_RESTRICCIONES_CONFIG_FILE = os.path.join(CONFIG_DIR, "fo_restricciones_config.json")
ESCUADRIA_SPEEDS_XLSX_RUNTIME = os.path.join(RUNTIME_ROOT, "app", "frontend", "modelo", "Velocidades Sorter.xlsx")
ESCUADRIA_SPEEDS_XLSX_RESOURCE = os.path.join(RESOURCE_ROOT, "app", "frontend", "modelo", "Velocidades Sorter.xlsx")
VELOCIDADES_LUGLOADER_FILE_RUNTIME = os.path.join(RUNTIME_ROOT, "app", "frontend", "modelo", "velocidades_Lugloader.json")
VELOCIDADES_LUGLOADER_FILE_RESOURCE = os.path.join(RESOURCE_ROOT, "app", "frontend", "modelo", "velocidades_Lugloader.json")

# Environmental Configuration
TISA_HOST = os.getenv("TISA_HOST", "192.168.22.10")

# PostgreSQL Configuration
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = env_int("POSTGRES_PORT", 5432, 1, 65535)
POSTGRES_DB = os.getenv("POSTGRES_DB", "drymill_db")
POSTGRES_USER = os.getenv("POSTGRES_USER", "drymill_user")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "")
MONGO_PORT = env_int("MONGO_PORT", 27017, 1, 65535)
MONGO_TIMEOUT_MS = env_int("MONGO_TIMEOUT_MS", 5000, 500, 60000)
MONGO_SOCKET_TIMEOUT_MS = env_int("MONGO_SOCKET_TIMEOUT_MS", 10000, 500, 120000)
STOMP_PORT = env_int("STOMP_PORT", 61613, 1, 65535)
STOMP_TOPIC = "/exchange/model/board.new"
POLL_INTERVAL_SECONDS = float(os.getenv("POLL_INTERVAL_SECONDS", "1.0"))

# Raw piece feed (outside Mongo): exclusive counter via STOMP events.
RAW_COUNTER_ENABLED = str(os.getenv("RAW_COUNTER_ENABLED", "true")).strip().lower() in {"1", "true", "yes", "on"}
RAW_COUNTER_STOMP_USER = os.getenv("RAW_COUNTER_STOMP_USER", "tisa")
RAW_COUNTER_STOMP_PASS = os.getenv("RAW_COUNTER_STOMP_PASS", "tisa")
RAW_COUNTER_RECONNECT_SECONDS = env_int("RAW_COUNTER_RECONNECT_SECONDS", 2, 1, 60)
RAW_COUNTER_TOPICS = [
    t.strip() for t in str(
        os.getenv(
            "RAW_COUNTER_TOPICS",
            "/exchange/model/board.new,/exchange/model/piece.new,/topic/pieces,/topic/dry_mill.pieces",
        )
    ).split(",") if t.strip()
]

# Cache TTLs
TODAY_STATS_CACHE_TTL_SECONDS = env_int("TODAY_STATS_CACHE_TTL_SECONDS", 15, 3, 120)
SHIFT_HISTORY_CACHE_TTL_SECONDS = env_int("SHIFT_HISTORY_CACHE_TTL_SECONDS", 20, 3, 180)
CATALOG_TTL_SECONDS = env_int("CATALOG_TTL_SECONDS", 300, 60, 3600)

# Security and CORS
API_KEY = os.getenv("API_KEY", "")
ALLOW_CLIENT_KEY_ENDPOINT = str(os.getenv("ALLOW_CLIENT_KEY_ENDPOINT", "false")).strip().lower() in {"1", "true", "yes", "on"}
ALLOWED_CORS_ORIGINS = [
    o.strip() for o in os.getenv("ALLOWED_CORS_ORIGINS", "").split(",") if o.strip()
]
APP_ENV = os.getenv("APP_ENV", "production")
