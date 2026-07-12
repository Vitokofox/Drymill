#!/usr/bin/env python3
"""Monitorea en vivo datos de piezas (por defecto: lug_id).

Escucha eventos STOMP de TISA y muestra por consola:
- Ultimo valor y rango por campo
- Tasa de eventos por minuto
- Comportamiento del carrusel lug_id (wrap 0->198, saltos)
- Tabla de ultimos eventos

Uso rapido:
  python scripts/watch_lug_triplet_live.py
    python scripts/watch_lug_triplet_live.py --fields lug_id,measured_length
  python scripts/watch_lug_triplet_live.py --host 192.168.22.10 --filter datalogger_product
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Deque, Dict, List, Optional, Tuple

try:
    import stomp
except ImportError:
    print("ERROR: Falta dependencia stomp.py. Instalar con: pip install stomp.py")
    sys.exit(1)

try:
    import pymongo
    from bson import ObjectId
except Exception:
    pymongo = None
    ObjectId = None


RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[91m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
BLUE = "\033[94m"


def _clear() -> None:
    os.system("cls" if os.name == "nt" else "clear")


def _now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _to_number(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except Exception:
            return None
    return None


def _extract_path(doc: Dict[str, Any], path: str) -> Any:
    cur: Any = doc
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _fmt(v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


class LiveState:
    def __init__(self, fields: List[str], max_rows: int):
        self.lock = threading.Lock()
        self.fields = fields
        self.max_rows = max_rows

        self.connected = False
        self.connected_at = "--:--:--"
        self.last_error = ""
        self.total_events = 0
        self.events_60s: Deque[float] = deque(maxlen=5000)
        self.rows: Deque[Dict[str, Any]] = deque(maxlen=max_rows)
        self.last_piece_mono: Optional[float] = None

        self.field_stats: Dict[str, Dict[str, Any]] = {}
        for f in fields:
            self.field_stats[f] = {
                "last": None,
                "min": None,
                "max": None,
                "changes": 0,
                "missing": 0,
            }

        self.prev_lug: Optional[int] = None
        self.wrap_0_to_198 = 0
        self.wrap_198_to_0 = 0
        self.backward_steps = 0
        self.forward_steps = 0
        self.large_jumps: Deque[Tuple[int, int, str]] = deque(maxlen=8)
        self.wrap_events: Deque[Dict[str, Any]] = deque(maxlen=12)
        self._last_wrap_mono: Optional[float] = None
        self._last_wrap_total_events: Optional[int] = None

    def on_connect(self) -> None:
        with self.lock:
            self.connected = True
            self.connected_at = _now_hms()
            self.last_error = ""

    def on_disconnect(self) -> None:
        with self.lock:
            self.connected = False

    def on_error(self, text: str) -> None:
        with self.lock:
            self.last_error = text[:180]

    def ingest(self, payload: Dict[str, Any], destination: str) -> None:
        now = time.monotonic()
        at = _now_hms()

        lug_raw = payload.get("lug_id")
        lug_int: Optional[int] = None
        if isinstance(lug_raw, int):
            lug_int = lug_raw

        row: Dict[str, Any] = {
            "at": at,
            "dest": destination,
        }

        with self.lock:
            self.total_events += 1
            self.last_piece_mono = now
            self.events_60s.append(now)

            while self.events_60s and now - self.events_60s[0] > 60.0:
                self.events_60s.popleft()

            for f in self.fields:
                value = _extract_path(payload, f)
                row[f] = value
                stats = self.field_stats[f]

                if value is None:
                    stats["missing"] += 1
                if stats["last"] != value:
                    if stats["last"] is not None:
                        stats["changes"] += 1
                    stats["last"] = value

                n = _to_number(value)
                if n is not None:
                    if stats["min"] is None or n < stats["min"]:
                        stats["min"] = n
                    if stats["max"] is None or n > stats["max"]:
                        stats["max"] = n

            if lug_int is not None:
                if self.prev_lug is not None:
                    a = self.prev_lug
                    b = lug_int
                    if a == 0 and b == 198:
                        self.wrap_0_to_198 += 1
                        self._record_wrap(now, at, "0->198", a, b)
                    elif a == 198 and b == 0:
                        self.wrap_198_to_0 += 1
                        self._record_wrap(now, at, "198->0", a, b)
                    elif b < a:
                        self.backward_steps += 1
                    elif b > a:
                        self.forward_steps += 1

                    expected_ok = (
                        (b == a - 1)
                        or (a == 0 and b == 198)
                        or (a == 198 and b == 0)
                        or (b == a)
                    )
                    if not expected_ok:
                        self.large_jumps.appendleft((a, b, at))

                self.prev_lug = lug_int

            self.rows.appendleft(row)

    def _record_wrap(self, now_mono: float, at: str, wrap_type: str, from_lug: int, to_lug: int) -> None:
        dt_s = None
        de = None
        if self._last_wrap_mono is not None:
            dt_s = round(now_mono - self._last_wrap_mono, 3)
        if self._last_wrap_total_events is not None:
            de = int(self.total_events - self._last_wrap_total_events)

        self.wrap_events.appendleft(
            {
                "at": at,
                "type": wrap_type,
                "from": from_lug,
                "to": to_lug,
                "delta_seconds": dt_s,
                "delta_events": de,
                "event_index": int(self.total_events),
            }
        )
        self._last_wrap_mono = now_mono
        self._last_wrap_total_events = int(self.total_events)


class LineStopSnapshotter:
    def __init__(self, host: str, port: int, db_name: str):
        self.host = host
        self.port = port
        self.db_name = db_name
        self.client = None
        self.db = None
        self.reasons: Dict[int, Dict[str, Any]] = {}
        self.last_snapshot: Dict[str, Any] = {
            "ok": False,
            "line_infos_10m": 0,
            "dead_times_10m": 0,
            "last_line_info": None,
            "last_dead_time": None,
            "error": "",
        }
        self._last_refresh_mono = 0.0

    def connect(self) -> bool:
        if pymongo is None:
            return False
        try:
            self.client = pymongo.MongoClient(
                self.host,
                self.port,
                serverSelectionTimeoutMS=4000,
                connectTimeoutMS=4000,
                socketTimeoutMS=4000,
                maxPoolSize=2,
            )
            self.db = self.client[self.db_name]
            self._load_reasons()
            self.last_snapshot["ok"] = True
            self.last_snapshot["error"] = ""
            return True
        except Exception as e:
            self.client = None
            self.db = None
            self.last_snapshot["ok"] = False
            self.last_snapshot["error"] = str(e)
            return False

    def _load_reasons(self) -> None:
        self.reasons = {}
        if self.db is None:
            return
        try:
            for r in self.db["dead_time_reasons"].find({}, {"_id": 0, "reason": 1, "tag": 1, "text": 1}):
                rid = r.get("reason")
                if isinstance(rid, int):
                    self.reasons[rid] = r
        except Exception:
            self.reasons = {}

    def close(self) -> None:
        try:
            if self.client is not None:
                self.client.close()
        except Exception:
            pass

    def refresh(self, min_period_s: float = 1.5) -> Dict[str, Any]:
        now_mono = time.monotonic()
        if now_mono - self._last_refresh_mono < min_period_s:
            return self.last_snapshot
        self._last_refresh_mono = now_mono

        if self.db is None:
            self.last_snapshot["ok"] = False
            self.last_snapshot["error"] = "Mongo no conectado"
            return self.last_snapshot

        try:
            now = datetime.now()
            since_10m = now - timedelta(minutes=10)

            li_coll = self.db["line_infos"]
            dt_coll = self.db["dead_times"]

            li_last = li_coll.find_one({}, sort=[("_id", -1)], projection={"_id": 0, "timestamp": 1, "type": 1, "reason": 1})
            dt_last = dt_coll.find_one({}, sort=[("_id", -1)], projection={"_id": 0, "timestamp": 1, "type": 1, "reason": 1, "duration": 1})

            li_10m = li_coll.count_documents({"timestamp": {"$gte": since_10m}})
            dt_10m = dt_coll.count_documents({"timestamp": {"$gte": since_10m}})

            def enrich_reason(doc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
                if not isinstance(doc, dict):
                    return None
                out = dict(doc)
                rid = out.get("reason")
                meta = self.reasons.get(rid) if isinstance(rid, int) else None
                out["reason_tag"] = (meta or {}).get("tag")
                out["reason_text"] = (meta or {}).get("text")
                return out

            self.last_snapshot = {
                "ok": True,
                "line_infos_10m": int(li_10m),
                "dead_times_10m": int(dt_10m),
                "last_line_info": enrich_reason(li_last),
                "last_dead_time": enrich_reason(dt_last),
                "error": "",
            }
        except Exception as e:
            self.last_snapshot = {
                **self.last_snapshot,
                "ok": False,
                "error": str(e),
            }

        return self.last_snapshot


class MongoResolver:
    def __init__(self, host: str, port: int, db_name: str, coll_name: str):
        self.host = host
        self.port = port
        self.db_name = db_name
        self.coll_name = coll_name
        self.client = None
        self.coll = None
        self.cache: Dict[str, Dict[str, Any]] = {}

    def connect(self) -> bool:
        if pymongo is None:
            return False
        try:
            self.client = pymongo.MongoClient(
                self.host,
                self.port,
                serverSelectionTimeoutMS=4000,
                connectTimeoutMS=4000,
                socketTimeoutMS=4000,
                maxPoolSize=2,
            )
            db = self.client[self.db_name]
            self.coll = db[self.coll_name]
            return True
        except Exception:
            self.client = None
            self.coll = None
            return False

    def close(self) -> None:
        try:
            if self.client is not None:
                self.client.close()
        except Exception:
            pass

    def get_doc(self, doc_id: str) -> Optional[Dict[str, Any]]:
        if not doc_id:
            return None
        if doc_id in self.cache:
            return self.cache[doc_id]
        if self.coll is None:
            return None
        try:
            oid = ObjectId(doc_id) if ObjectId is not None else doc_id
            doc = self.coll.find_one({"_id": oid}, projection={"_id": 0})
            if isinstance(doc, dict):
                self.cache[doc_id] = doc
                if len(self.cache) > 2000:
                    # Simple cache control to avoid unbounded growth.
                    self.cache = dict(list(self.cache.items())[-1200:])
                return doc
            return None
        except Exception:
            return None


class LiveListener(stomp.ConnectionListener):
    def __init__(self, state: LiveState, topic_filter: str, resolver: Optional[MongoResolver]):
        self.state = state
        self.topic_filter = (topic_filter or "").lower().strip()
        self.resolver = resolver

    def on_connected(self, frame):
        self.state.on_connect()

    def on_disconnected(self):
        self.state.on_disconnect()

    def on_error(self, frame):
        txt = str(getattr(frame, "body", "") or "")
        self.state.on_error(f"broker-error: {txt}")

    def on_message(self, frame):
        destination = str((frame.headers or {}).get("destination") or "")
        if self.topic_filter and self.topic_filter not in destination.lower():
            return

        body = str(getattr(frame, "body", "") or "")
        try:
            payload = json.loads(body)
        except Exception:
            return
        if not isinstance(payload, dict):
            return

        # STOMP suele traer solo evento liviano:
        # {"object":{"id":"...","model":"datalogger_product"},"method":"create"}
        # En ese caso, resuelve documento real por Mongo para extraer campos lug_id/fence_pos/bin_id.
        obj = payload.get("object") if isinstance(payload.get("object"), dict) else None
        if obj and str(obj.get("model") or "") == "datalogger_product":
            obj_id = str(obj.get("id") or "").strip()
            if self.resolver is not None and obj_id:
                doc = self.resolver.get_doc(obj_id)
                if isinstance(doc, dict):
                    payload = doc

        self.state.ingest(payload, destination)


def render(state: LiveState, host: str, port: int, line_snapshot: Optional[Dict[str, Any]] = None) -> None:
    with state.lock:
        connected = state.connected
        connected_at = state.connected_at
        total_events = state.total_events
        eps_60 = len(state.events_60s)
        last_error = state.last_error
        fields = list(state.fields)
        stats = {k: dict(v) for k, v in state.field_stats.items()}
        rows = list(state.rows)
        wrap_0_to_198 = state.wrap_0_to_198
        wrap_198_to_0 = state.wrap_198_to_0
        backward = state.backward_steps
        forward = state.forward_steps
        jumps = list(state.large_jumps)
        wrap_events = list(state.wrap_events)
        last_piece_mono = state.last_piece_mono

    _clear()
    status = f"{GREEN}CONECTADO{RESET}" if connected else f"{RED}DESCONECTADO{RESET}"
    print(f"{BOLD}{BLUE}=== MONITOR 3 DATOS EN VIVO (TISA) ==={RESET}")
    print(
        f"Estado: {status}  |  Host: {host}:{port}  |  Desde: {connected_at}  |  Ahora: {_now_hms()}"
    )
    print(f"Eventos totales: {BOLD}{total_events}{RESET}  |  Ultimos 60s: {BOLD}{eps_60}{RESET}")
    sec_no_piece = "-"
    if last_piece_mono is not None:
        sec_no_piece = f"{(time.monotonic() - last_piece_mono):.1f}s"
    print(f"Sin pieza nueva: {BOLD}{sec_no_piece}{RESET}")
    if last_error:
        print(f"{YELLOW}Ultimo error: {last_error}{RESET}")

    if line_snapshot is not None:
        print("\n" + f"{BOLD}Comparacion en linea (piezas vs detenciones){RESET}")
        if not line_snapshot.get("ok"):
            print(f"- Estado Mongo comparativo: {RED}no disponible{RESET} ({line_snapshot.get('error')})")
        else:
            print(
                f"- Actividad 10m -> line_infos: {line_snapshot.get('line_infos_10m', 0)} | "
                f"dead_times: {line_snapshot.get('dead_times_10m', 0)}"
            )
            li = line_snapshot.get("last_line_info") or {}
            dt = line_snapshot.get("last_dead_time") or {}
            print(
                "- Ult line_info: "
                f"ts={_fmt(li.get('timestamp'))} type={_fmt(li.get('type'))} reason_id={_fmt(li.get('reason'))} "
                f"tag={_fmt(li.get('reason_tag'))}"
            )
            print(
                "- Ult dead_time: "
                f"ts={_fmt(dt.get('timestamp'))} type={_fmt(dt.get('type'))} reason_id={_fmt(dt.get('reason'))} "
                f"dur={_fmt(dt.get('duration'))} text={_fmt(dt.get('reason_text'))[:80]}"
            )

    print("\n" + f"{BOLD}Campos monitoreados{RESET}: " + ", ".join(fields) + ", wrap_0_to_198, wrap_198_to_0")
    for f in fields:
        s = stats[f]
        print(
            f"- {f:<22} last={_fmt(s['last']):<10} min={_fmt(s['min']):<10} "
            f"max={_fmt(s['max']):<10} cambios={s['changes']:<6} missing={s['missing']}"
        )
    print(
        f"- {'wrap_0_to_198':<22} last={wrap_0_to_198:<10} min={0:<10} "
        f"max={wrap_0_to_198:<10} cambios={wrap_0_to_198:<6} missing=0"
    )
    print(
        f"- {'wrap_198_to_0':<22} last={wrap_198_to_0:<10} min={0:<10} "
        f"max={wrap_198_to_0:<10} cambios={wrap_198_to_0:<6} missing=0"
    )

    print("\n" + f"{BOLD}Comportamiento lug_id{RESET}")
    print(
        f"- wraps 0->198: {wrap_0_to_198} | wraps 198->0: {wrap_198_to_0} | "
        f"pasos atras: {backward} | pasos adelante: {forward}"
    )
    if jumps:
        print(f"- saltos no esperados (ultimos {len(jumps)}):")
        for a, b, at in jumps[:5]:
            print(f"  {at}  {a} -> {b}")

    print("\n" + f"{BOLD}Salto entre wraps{RESET}")
    if not wrap_events:
        print("- aun no hay wraps detectados en esta sesion")
    else:
        dts = [w.get("delta_seconds") for w in wrap_events if isinstance(w.get("delta_seconds"), (int, float))]
        des = [w.get("delta_events") for w in wrap_events if isinstance(w.get("delta_events"), int)]
        if dts and des:
            avg_dt = sum(dts) / len(dts)
            avg_de = sum(des) / len(des)
            print(f"- promedio salto wraps: {avg_dt:.2f}s | {avg_de:.1f} eventos")
        print("- ultimos wraps:")
        for w in wrap_events[:5]:
            ds = "-" if w.get("delta_seconds") is None else f"{w.get('delta_seconds'):.2f}s"
            de = "-" if w.get("delta_events") is None else str(w.get("delta_events"))
            print(
                f"  {w.get('at')}  {w.get('type')} ({w.get('from')}->{w.get('to')})  "
                f"salto={ds}, eventos={de}"
            )

    print("\n" + f"{BOLD}Ultimos eventos{RESET}")
    header_fields = "  ".join([f"{f[:14]:<14}" for f in fields])
    print(f"{DIM}hora      {header_fields}  topic{RESET}")
    for r in rows[: min(20, len(rows))]:
        vals = "  ".join([f"{_fmt(r.get(f))[:14]:<14}" for f in fields])
        dest = str(r.get("dest") or "")
        print(f"{r.get('at','--:--:--'):<8}  {vals}  {dest[:42]}")

    print(f"\n{DIM}Ctrl+C para salir{RESET}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitorea 3 datos en vivo desde STOMP TISA")
    parser.add_argument("--host", default="192.168.22.10", help="Host STOMP")
    parser.add_argument("--port", type=int, default=61613, help="Puerto STOMP")
    parser.add_argument("--user", default="tisa", help="Usuario STOMP")
    parser.add_argument("--password", default="tisa", help="Password STOMP")
    parser.add_argument(
        "--topic",
        default="/exchange/model/#",
        help="Topic a suscribir (wildcard permitido)",
    )
    parser.add_argument(
        "--filter",
        default="datalogger_product",
        help="Filtro por substring de destination",
    )
    parser.add_argument(
        "--fields",
        default="lug_id",
        help="Lista de campos separados por coma (dot-path permitido)",
    )
    parser.add_argument("--rows", type=int, default=60, help="Filas retenidas para historial")
    parser.add_argument("--refresh", type=float, default=0.5, help="Segundos de refresco")
    parser.add_argument("--mongo-host", default="192.168.22.10", help="Host Mongo para resolver object.id")
    parser.add_argument("--mongo-port", type=int, default=27017, help="Puerto Mongo")
    parser.add_argument("--mongo-db", default="dry_mill", help="Base Mongo")
    parser.add_argument("--mongo-coll", default="datalogger_products", help="Coleccion Mongo")
    parser.add_argument(
        "--compare-line",
        action="store_true",
        help="Activa comparacion en linea con line_infos/dead_times",
    )
    args = parser.parse_args()

    fields = [x.strip() for x in str(args.fields).split(",") if x.strip()]
    if len(fields) < 1:
        print("ERROR: Debes indicar al menos 1 campo en --fields")
        return 2
    fields = fields[:3]

    state = LiveState(fields=fields, max_rows=max(20, args.rows))

    resolver: Optional[MongoResolver] = None
    if pymongo is not None:
        tmp = MongoResolver(args.mongo_host, args.mongo_port, args.mongo_db, args.mongo_coll)
        if tmp.connect():
            resolver = tmp

    listener = LiveListener(state=state, topic_filter=args.filter, resolver=resolver)

    cmp_snapshotter: Optional[LineStopSnapshotter] = None
    if args.compare_line and pymongo is not None:
        tmp_cmp = LineStopSnapshotter(args.mongo_host, args.mongo_port, args.mongo_db)
        if tmp_cmp.connect():
            cmp_snapshotter = tmp_cmp

    conn = stomp.Connection([(args.host, args.port)], reconnect_attempts_max=20)
    conn.set_listener("triplet", listener)

    print(f"Conectando a {args.host}:{args.port}...")
    try:
        conn.connect(args.user, args.password, wait=True)
        conn.subscribe(destination=args.topic, id="triplet_1", ack="auto")
    except Exception as e:
        print(f"No se pudo conectar: {e}")
        return 1

    try:
        while True:
            cmp_snapshot = cmp_snapshotter.refresh() if cmp_snapshotter is not None else None
            render(state, args.host, args.port, line_snapshot=cmp_snapshot)
            time.sleep(max(0.1, args.refresh))
    except KeyboardInterrupt:
        pass
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass
        if resolver is not None:
            resolver.close()
        if cmp_snapshotter is not None:
            cmp_snapshotter.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
