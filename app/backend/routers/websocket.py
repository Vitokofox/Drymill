import json
import asyncio
import threading
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from datetime import datetime
from typing import List
from bson import ObjectId
from core.logging import api_logger

try:
    from bson.decimal128 import Decimal128
except ImportError:
    Decimal128 = None

class BsonEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, ObjectId):
            return str(o)
        if isinstance(o, datetime):
            return o.isoformat()
        if Decimal128 and isinstance(o, Decimal128):
            return float(str(o))
        return super().default(o)

router = APIRouter()

active_clients: List[WebSocket] = []
active_clients_lock = threading.Lock()
loop: asyncio.AbstractEventLoop = None

async def broadcast_realtime(payload: str):
    """Broadcasts a payload to all live websocket clients safely."""
    with active_clients_lock:
        clients_snapshot = list(active_clients)

    disconnected = []
    for client in clients_snapshot:
        try:
            await client.send_text(payload)
        except Exception:
            disconnected.append(client)

    if disconnected:
        with active_clients_lock:
            for client in disconnected:
                if client in active_clients:
                    active_clients.remove(client)

def broadcast_from_thread(payload: str):
    """Helper to dispatch broadcast from background threads to uvicorn loop."""
    global loop
    if loop is not None and loop.is_running():
        asyncio.run_coroutine_threadsafe(broadcast_realtime(payload), loop)

# Callbacks to register with core.mongo and core.stomp
def on_piece_polled_callback(doc: dict):
    # Enrich piece payload for frontend compat
    # (Extracting display_name, display_length already done or handled here)
    # We copy the fields matching the legacy poller:
    try:
        from industrial.sensors import extract_length, extract_product_name
        import repositories.json_config_repository as json_repo
        
        # Load catalog for name lookup
        catalog = {}
        if hasattr(json_repo, "load_product_catalog"):
            catalog = json_repo.load_product_catalog()
            
        doc_copy = dict(doc)
        doc_copy['display_length'] = extract_length(doc_copy)
        doc_copy['display_name'] = extract_product_name(doc_copy, catalog)
        
        payload = json.dumps({"type": "piece_update", "data": doc_copy}, cls=BsonEncoder)
        broadcast_from_thread(payload)
    except Exception as e:
        api_logger.error(f"Error handling polled piece callback: {e}", exc_info=True)

def on_stomp_msg_callback(msg: str):
    broadcast_from_thread(msg)

@router.websocket("/ws/live")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    with active_clients_lock:
        active_clients.append(websocket)
        total = len(active_clients)
    api_logger.info(f"WS Client Connected. Total active: {total}")
    try:
        while True:
            # Keepalive / listen for client ping-pong
            await websocket.receive_text()
    except WebSocketDisconnect:
        with active_clients_lock:
            if websocket in active_clients:
                active_clients.remove(websocket)
            total = len(active_clients)
        api_logger.info(f"WS Client Disconnected. Total active: {total}")
