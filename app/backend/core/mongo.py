import pymongo
import time
import threading
from datetime import datetime
from core.config import TISA_HOST, MONGO_PORT, MONGO_TIMEOUT_MS, MONGO_SOCKET_TIMEOUT_MS, POLL_INTERVAL_SECONDS, env_int
from core.logging import db_logger

# State variables
client = None
db = None
DEMO_MODE = False

# Circuit Breaker variables
_db_error_count = 0
_db_error_window_start = 0.0
_db_circuit_lock = threading.Lock()

DB_CIRCUIT_THRESHOLD = env_int("DB_CIRCUIT_THRESHOLD", 5, 1, 20)
DB_CIRCUIT_WINDOW_SECONDS = 60.0
DB_RECOVERY_INTERVAL_SECONDS = env_int("DB_RECOVERY_INTERVAL_SECONDS", 15, 5, 300)

# Decoupled Real-time update callbacks (e.g. registered by WebSocket handlers)
# Callbacks signature: callback(doc: dict)
_on_piece_polled_callbacks = []
_callbacks_lock = threading.Lock()

def register_piece_polled_callback(callback):
    with _callbacks_lock:
        if callback not in _on_piece_polled_callbacks:
            _on_piece_polled_callbacks.append(callback)

def notify_piece_polled(doc: dict):
    with _callbacks_lock:
        callbacks = list(_on_piece_polled_callbacks)
    for callback in callbacks:
        try:
            callback(doc)
        except Exception as e:
            db_logger.error(f"Error in piece polled callback: {e}", exc_info=True)

def switch_to_offline_sim_mode(reason: str):
    global DEMO_MODE, db, _db_error_count, _db_error_window_start
    with _db_circuit_lock:
        if DEMO_MODE and db is None:
            return  # Already offline
        now_ts = time.time()
        if now_ts - _db_error_window_start > DB_CIRCUIT_WINDOW_SECONDS:
            _db_error_count = 0
            _db_error_window_start = now_ts
        _db_error_count += 1
        if _db_error_count < DB_CIRCUIT_THRESHOLD:
            db_logger.info(f"Transient DB error {_db_error_count}/{DB_CIRCUIT_THRESHOLD}: {reason}")
            return
        db_logger.warning(f"CIRCUIT OPEN ({_db_error_count} errors in {DB_CIRCUIT_WINDOW_SECONDS}s). Reason: {reason}")
        DEMO_MODE = True
        db = None

def _run_db_recovery_loop():
    """Tries to reconnect to MongoDB periodically when DEMO_MODE is active."""
    global DEMO_MODE, db, client, _db_error_count, _db_error_window_start
    while True:
        time.sleep(DB_RECOVERY_INTERVAL_SECONDS)
        with _db_circuit_lock:
            if not DEMO_MODE or db is not None:
                continue  # Nothing to recover
        
        try:
            db_logger.info(f"Attempting to reconnect to MongoDB at {TISA_HOST}:{MONGO_PORT}...")
            new_client = pymongo.MongoClient(
                TISA_HOST,
                MONGO_PORT,
                serverSelectionTimeoutMS=MONGO_TIMEOUT_MS,
                connectTimeoutMS=MONGO_TIMEOUT_MS,
                socketTimeoutMS=MONGO_SOCKET_TIMEOUT_MS,
                retryWrites=True,
            )
            new_client.server_info()
            with _db_circuit_lock:
                client = new_client
                db = new_client.dry_mill
                DEMO_MODE = False
                _db_error_count = 0
                _db_error_window_start = 0.0
            db_logger.info(f"CIRCUIT CLOSED — Reconnected to MongoDB at {TISA_HOST}")
            
            # Restart the database poll bridge
            threading.Thread(target=run_db_poll_bridge, daemon=True).start()
        except Exception as e:
            db_logger.error(f"MongoDB recovery attempt failed: {e}")

def run_db_poll_bridge():
    """MongoDB real-time poller that runs in a background thread."""
    global db
    db_logger.info("Starting MongoDB Real-Time Poller...")
    if db is None:
        db_logger.warning("No DB connection. Exiting poller thread.")
        return
        
    try:
        last_doc = db.datalogger_products.find_one(sort=[('created_at', -1)])
        last_dt = last_doc['created_at'] if last_doc else datetime.utcnow()
    except Exception as e:
        db_logger.error(f"Poll init error: {e}", exc_info=True)
        switch_to_offline_sim_mode(f"poll init failed: {e}")
        return

    while True:
        try:
            time.sleep(POLL_INTERVAL_SECONDS)
            if db is None:
                db_logger.warning("DB connection lost. Stopping poller thread.")
                break
            
            docs = list(db.datalogger_products.find({"created_at": {"$gt": last_dt}}).sort("created_at", 1))
            if docs:
                for doc in docs:
                    notify_piece_polled(doc)
                last_dt = docs[-1]['created_at']
        except Exception as e:
            db_logger.error(f"Poll runtime error: {e}", exc_info=True)
            switch_to_offline_sim_mode(f"poll runtime failed: {e}")
            break

# Initial Connection Setup
try:
    db_logger.info(f"Connecting to MongoDB at {TISA_HOST}:{MONGO_PORT}...")
    client = pymongo.MongoClient(
        TISA_HOST,
        MONGO_PORT,
        serverSelectionTimeoutMS=MONGO_TIMEOUT_MS,
        connectTimeoutMS=MONGO_TIMEOUT_MS,
        socketTimeoutMS=MONGO_SOCKET_TIMEOUT_MS,
        retryWrites=True,
    )
    client.server_info()
    db = client.dry_mill
    db_logger.info(f"Connected to Tisa MongoDB at {TISA_HOST}")
except Exception as e:
    db_logger.warning(f"Could not connect to MongoDB. Entering DEMO MODE. Error: {e}")
    DEMO_MODE = True
    db = None

# Start recovery loop thread
threading.Thread(target=_run_db_recovery_loop, daemon=True).start()
