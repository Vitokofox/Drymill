from fastapi import APIRouter
from datetime import datetime
from core.config import TISA_HOST
import core.mongo as mongo
import core.stomp as stomp
import core.sqlite as sqlite
import services.shift_service as shift_srv

router = APIRouter()

@router.get("/api/health")
def health():
    mongo_ok = False
    if mongo.db is not None:
        try:
            mongo.client.server_info()
            mongo_ok = True
        except:
            pass

    sqlite_ok = False
    try:
        with sqlite.get_sqlite_conn() as conn:
            conn.execute("SELECT 1").fetchone()
            sqlite_ok = True
    except:
        pass

    stomp_ok = stomp.raw_counter_state.get("connected", False)

    overall_status = "online"
    if not mongo_ok or not sqlite_ok or not stomp_ok:
        overall_status = "degraded"

    return {
        "status": "online",  # Compatibility with legacy
        "tisa_server": TISA_HOST,
        "health_status": overall_status,
        "checks": {
            "backend": "online",
            "mongodb": "online" if mongo_ok else "offline",
            "sqlite": "online" if sqlite_ok else "offline",
            "stomp": "online" if stomp_ok else "offline",
        }
    }

@router.get("/api/system/runtime-status")
def get_runtime_status():
    now = datetime.now()
    quiet = shift_srv.is_operations_quiet_window(now)
    with stomp.raw_counter_lock:
        raw_connected = bool(stomp.raw_counter_state.get("connected"))
        raw_last_error = stomp.raw_counter_state.get("last_error")
    db_available = mongo.db is not None
    degraded_mode = mongo.DEMO_MODE or (not db_available) or (not raw_connected)
    
    return {
        "timestamp": now.isoformat(),
        "quiet_window": quiet,
        "quiet_window_label": "17:30-00:00",
        "line_expected_active": not quiet,
        "recommended_poll_seconds": 60 if quiet else 5,
        "db_available": db_available,
        "stomp_connected": raw_connected,
        "stomp_last_error": raw_last_error,
        "demo_mode": bool(mongo.DEMO_MODE),
        "degraded_mode": degraded_mode,
        "message": (
            "Ventana sin línea activa; se recomienda refresco lento para evitar carga innecesaria."
            if quiet else "Línea activa. Refresco rápido recomendado."
        )
    }
