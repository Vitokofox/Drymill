import os
import sys
import asyncio
import threading
import uvicorn
import re
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse

# Core imports
from core.config import RESOURCE_ROOT, RAW_COUNTER_ENABLED, FRONTEND_DIR
from core.logging import logger as system_logger
from core.security import setup_cors
from core.sqlite import init_indicadores_history_db, init_speed_history_db
import core.sqlite as sqlite_core

# Core database connection objects
import core.mongo as mongo
import core.stomp as stomp

# Import routers
from routers import (
    health,
    turnos,
    programas,
    velocidad,
    reportes,
    buzones,
    configuracion,
    simulacion,
    websocket,
)

app = FastAPI(
    title="DryMill 2.0 Backend",
    description="Refactored DryMill API services and real-time processing"
)

# 1. CORS Configuration
setup_cors(app)

# 2. Register Routers
app.include_router(health.router)
app.include_router(turnos.router)
app.include_router(programas.router)
app.include_router(velocidad.router)
app.include_router(reportes.router)
app.include_router(buzones.router)
app.include_router(configuracion.router)
app.include_router(simulacion.router)
app.include_router(websocket.router)

# 3. Mount Frontend Statics
# Ensure path exists or fallback gracefully
if not os.path.exists(FRONTEND_DIR):
    # Try project root app/frontend direct fallback
    FRONTEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend"))

FRONTEND_V2_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend_v2"))
if os.path.exists(FRONTEND_V2_DIR):
    system_logger.info(f"Mounting static files (v2) from: {FRONTEND_V2_DIR}")
    
    @app.get("/v2")
    def redirect_to_v2_slash():
        return RedirectResponse(url="/v2/")

    app.mount("/v2", StaticFiles(directory=FRONTEND_V2_DIR, html=True), name="static_v2")

system_logger.info(f"Mounting static files from: {FRONTEND_DIR}")
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")

def normalize_api_host(raw_host: str) -> str:
    host = str(raw_host or "").strip()
    if not host:
        return "0.0.0.0"
    host = re.sub(r"^https?://", "", host, flags=re.IGNORECASE)
    host = host.split("/", 1)[0].strip()
    if ":" in host and host.count(":") == 1:
        host = host.split(":", 1)[0].strip()
    return host or "0.0.0.0"

@app.on_event("startup")
async def startup_event():
    system_logger.info("Initializing DryMill 2.0 Backend Startup Sequence...")
    
    # Capture the running event loop for thread-safe websocket broadcasts
    running_loop = asyncio.get_running_loop()
    websocket.loop = running_loop
    
    # Initialize SQLite history tables
    try:
        init_indicadores_history_db()
        init_speed_history_db()

        # Inicialización opcional de tablas MES/MOM.
        # Mantiene compatibilidad con versiones que aún no tienen estas funciones.
        for fn_name in (
            "init_mes_tables",
            "init_shift_instances_db",
            "init_production_programs_db",
            "init_production_program_db",
        ):
            fn = getattr(sqlite_core, fn_name, None)
            if callable(fn):
                fn()
                system_logger.info(f"SQLite MES init executed: {fn_name}")

        system_logger.info("SQLite history/MES databases initialized successfully.")
    except Exception as e:
        system_logger.error(f"Error initializing SQLite history databases: {e}", exc_info=True)
        
    # Register STOMP and MongoDB Real-Time Poller bridge callbacks
    mongo.register_piece_polled_callback(websocket.on_piece_polled_callback)
    stomp.register_stomp_msg_callback(websocket.on_stomp_msg_callback)
    
    # Trigger product catalog and sensor mapping loaders if defined
    try:
        import repositories.json_config_repository as json_repo
        import industrial.sensors as sensors_ind
        
        # Load initially
        if hasattr(json_repo, "update_product_catalog"):
            json_repo.update_product_catalog()
        elif hasattr(json_repo, "load_product_catalog"):
            json_repo.load_product_catalog()
            
        if hasattr(sensors_ind, "load_sensor_mappings"):
            sensors_ind.load_sensor_mappings()
            
        system_logger.info("Initial settings/catalog mappings loaded successfully.")
    except Exception as e:
        system_logger.error(f"Error loading catalogs/sensor mappings: {e}", exc_info=True)

    # Start MongoDB Real-Time Poller bridge thread (if not in DEMO/Offline mode)
    if not mongo.DEMO_MODE and mongo.db is not None:
        system_logger.info("Spawning MongoDB Poller bridge thread...")
        threading.Thread(target=mongo.run_db_poll_bridge, daemon=True).start()
    else:
        system_logger.warning("MongoDB not active or in DEMO mode. Skipping real-time MongoDB poller thread.")

    # Start STOMP raw piece counter bridge thread (if enabled)
    if RAW_COUNTER_ENABLED:
        system_logger.info("Spawning STOMP Raw Piece Counter bridge thread...")
        threading.Thread(target=stomp.run_raw_piece_counter_bridge, daemon=True).start()
    else:
        system_logger.warning("STOMP Raw Piece Counter disabled. Skipping STOMP counter thread.")

if __name__ == "__main__":
    from core.config import env_int
    api_host = normalize_api_host(os.getenv("API_HOST", "0.0.0.0"))
    api_port = env_int("API_PORT", 8000, 1, 65535)
    system_logger.info(f"Running DryMill 2.0 Dev Server on http://{api_host}:{api_port}")
    uvicorn.run(app, host=api_host, port=api_port)
