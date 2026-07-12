import stomp
import json
import time
import threading
from collections import deque
from datetime import datetime
from typing import Dict, Any, List
from core.config import (
    TISA_HOST,
    STOMP_PORT,
    RAW_COUNTER_ENABLED,
    RAW_COUNTER_STOMP_USER,
    RAW_COUNTER_STOMP_PASS,
    RAW_COUNTER_RECONNECT_SECONDS,
    RAW_COUNTER_TOPICS,
)
from core.logging import stomp_logger

# State variables
raw_counter_lock = threading.Lock()
raw_counter_state: Dict[str, Any] = {
    "started_at": datetime.now(),
    "connected": False,
    "last_event_at": None,
    "last_error": None,
    "topics": list(RAW_COUNTER_TOPICS),
    "total": 0,
    "minute_buckets": {},  # key: "YYYY-mm-ddTHH:MM", value: count
    "recent_keys": deque(maxlen=5000),
    "recent_events": deque(maxlen=50),
}

# Webhook callbacks for stomp real-time notifications
_on_stomp_msg_callbacks = []
_stomp_callbacks_lock = threading.Lock()

def register_stomp_msg_callback(callback):
    with _stomp_callbacks_lock:
        if callback not in _on_stomp_msg_callbacks:
            _on_stomp_msg_callbacks.append(callback)

def notify_stomp_msg(msg: str):
    with _stomp_callbacks_lock:
        callbacks = list(_on_stomp_msg_callbacks)
    for callback in callbacks:
        try:
            callback(msg)
        except Exception as e:
            stomp_logger.error(f"Error in stomp message callback: {e}", exc_info=True)

def parse_iso_or_none(value: str):
    try:
        if not value:
            return None
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None

def _nested_get(d: Dict, dotpath: str, default=None):
    cur = d
    for p in dotpath.split("."):
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p, default)
        if cur is default:
            return default
    return cur

def _raw_event_dt(payload: Dict[str, Any]) -> datetime:
    for key in ("created_at", "timestamp", "ts", "datetime", "date"):
        val = payload.get(key)
        if isinstance(val, datetime):
            return val
        if isinstance(val, (int, float)):
            try:
                sec = float(val) / 1000.0 if float(val) > 2_000_000_000 else float(val)
                return datetime.fromtimestamp(sec)
            except Exception:
                continue
        if isinstance(val, str):
            dt = parse_iso_or_none(val.replace("Z", "+00:00"))
            if isinstance(dt, datetime):
                return dt
    return datetime.now()

def _raw_piece_key(destination: str, payload: Dict[str, Any], fallback_body: str) -> str:
    candidates = (
        payload.get("_id"),
        payload.get("id"),
        payload.get("piece_id"),
        payload.get("board_id"),
        payload.get("serial"),
        payload.get("package_id"),
    )
    for c in candidates:
        if c not in (None, "", 0):
            return f"{destination}|{c}"
    return f"{destination}|{fallback_body[:120]}"

def _ingest_raw_piece_event(destination: str, body_text: str):
    payload: Dict[str, Any] = {}
    try:
        loaded = json.loads(body_text)
        if isinstance(loaded, dict):
            payload = loaded
    except Exception:
        payload = {}

    event_dt = _raw_event_dt(payload)
    minute_key = event_dt.strftime("%Y-%m-%dT%H:%M")
    event_key = _raw_piece_key(destination, payload, body_text)

    with raw_counter_lock:
        recent_keys = raw_counter_state["recent_keys"]
        if event_key in recent_keys:
            return
        recent_keys.append(event_key)
        raw_counter_state["total"] = int(raw_counter_state.get("total") or 0) + 1
        buckets = raw_counter_state["minute_buckets"]
        buckets[minute_key] = int(buckets.get(minute_key) or 0) + 1
        raw_counter_state["last_event_at"] = datetime.now()
        raw_counter_state["recent_events"].append({
            "at": event_dt.isoformat(),
            "destination": destination,
            "reject": payload.get("reject"),
            "stop": payload.get("stop"),
            "bin_id": payload.get("bin_id"),
            "grade_id": _nested_get(payload, "sensors.grading_sensor.mark_id"),
            "thickness": _nested_get(payload, "sensors.thickness_sensor.value"),
            "width": _nested_get(payload, "sensors.width_sensor.value"),
        })

class RawCounterStompListener(stomp.ConnectionListener):
    def on_error(self, frame):
        with raw_counter_lock:
            raw_counter_state["last_error"] = f"broker-error: {getattr(frame, 'body', '')}"
        stomp_logger.error(f"STOMP Raw Counter Broker Error: {getattr(frame, 'body', '')}")

    def on_message(self, frame):
        destination = ""
        try:
            destination = str((frame.headers or {}).get("destination") or "")
        except Exception:
            destination = ""
        body_text = str(getattr(frame, "body", "") or "")
        _ingest_raw_piece_event(destination, body_text)

class StompListener(stomp.ConnectionListener):
    def on_message(self, frame):
        try:
            msg = frame.body
            notify_stomp_msg(msg)
        except Exception as e:
            stomp_logger.error(f"STOMP General Listener Process Error: {e}", exc_info=True)

def run_raw_piece_counter_bridge():
    if not RAW_COUNTER_ENABLED:
        stomp_logger.info("STOMP Raw Piece Counter is disabled.")
        return

    subscription_topics = list(RAW_COUNTER_TOPICS) or ["/exchange/model/board.new"]
    stomp_logger.info(f"Starting STOMP Raw Piece Counter Bridge for topics: {subscription_topics}")
    
    while True:
        conn = None
        try:
            conn = stomp.Connection([(TISA_HOST, STOMP_PORT)])
            conn.set_listener("raw-counter", RawCounterStompListener())
            conn.connect(RAW_COUNTER_STOMP_USER, RAW_COUNTER_STOMP_PASS, wait=True)

            for idx, topic in enumerate(subscription_topics, start=1):
                conn.subscribe(destination=topic, id=idx, ack="auto")

            with raw_counter_lock:
                raw_counter_state["connected"] = True
                raw_counter_state["last_error"] = None
            stomp_logger.info(f"STOMP Raw Piece Counter Bridge connected to {TISA_HOST}:{STOMP_PORT}")

            while True:
                time.sleep(1.0)
                if not conn.is_connected():
                    raise RuntimeError("stomp disconnected")
        except Exception as e:
            with raw_counter_lock:
                raw_counter_state["connected"] = False
                raw_counter_state["last_error"] = str(e)
            stomp_logger.error(f"STOMP Raw Piece Counter Bridge Connection Error: {e}. Reconnecting in {RAW_COUNTER_RECONNECT_SECONDS}s...")
            time.sleep(RAW_COUNTER_RECONNECT_SECONDS)
        finally:
            try:
                if conn is not None and conn.is_connected():
                    conn.disconnect()
            except Exception:
                pass
