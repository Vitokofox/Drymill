#!/usr/bin/env python3
"""Carrusel en consola: escucha /exchange/model/datalogger_product.*.create
en tiempo real vía STOMP y muestra cada pieza con su lug_id y campos clave.

Uso:
  python scripts/watch_boards_stomp.py
  python scripts/watch_boards_stomp.py --host 192.168.22.10 --rows 20
  python scripts/watch_boards_stomp.py --filter datalogger_product
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict

try:
    import stomp
except ImportError:
    print("ERROR: Instale stomp.py:  pip install stomp.py")
    sys.exit(1)

# ── Colores ANSI ──────────────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
RED    = "\033[91m"
YELLOW = "\033[93m"
GREEN  = "\033[92m"
CYAN   = "\033[96m"
BLUE   = "\033[94m"
MAGENTA= "\033[95m"
DIM    = "\033[2m"
WHITE  = "\033[97m"

# ── Lock para acceso seguro a la cola ────────────────────────────────────────
_lock = threading.Lock()


def _clear() -> None:
    os.system("cls" if os.name == "nt" else "clear")


def _ts_now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _fmt_value(v: Any, depth: int = 0) -> str:
    """Formatea un valor para visualización compacta."""
    if v is None:
        return f"{DIM}null{RESET}"
    if isinstance(v, bool):
        return f"{GREEN}{v}{RESET}" if v else f"{RED}{v}{RESET}"
    if isinstance(v, (int, float)):
        return f"{CYAN}{v}{RESET}"
    if isinstance(v, str):
        return f"{WHITE}{v}{RESET}"
    if isinstance(v, dict):
        if depth >= 1:
            pairs = [f"{k}={_fmt_value(val, depth + 1)}" for k, val in list(v.items())[:4]]
            return "{" + ", ".join(pairs) + ("…" if len(v) > 4 else "") + "}"
        lines = []
        for k, val in v.items():
            lines.append(f"  {YELLOW}{k}{RESET}: {_fmt_value(val, depth + 1)}")
        return "\n".join(lines)
    if isinstance(v, list):
        if depth >= 1:
            return f"[{len(v)} items]"
        return f"[{len(v)} items]"
    return str(v)


def _render_frame(
    msg: Dict[str, Any],
    topic: str,
    raw: str,
    received_at: str,
) -> list[str]:
    """Construye las líneas de texto para mostrar un mensaje."""
    lines = []
    lines.append(f"{DIM}{'─' * 78}{RESET}")
    lines.append(
        f" {BOLD}{CYAN}{received_at}{RESET}  "
        f"{YELLOW}topic:{RESET} {WHITE}{topic}{RESET}"
    )
    lines.append(f"{DIM}{'─' * 78}{RESET}")

    if msg is None:
        # Payload no es JSON — mostrar raw
        lines.append(f" {DIM}(raw text){RESET}")
        for chunk in [raw[i:i+76] for i in range(0, min(len(raw), 400), 76)]:
            lines.append(f"  {WHITE}{chunk}{RESET}")
    else:
        # Payload JSON — mostrar campos clave primero, resto después
        priority_keys = [
            "lug_id", "bin_id", "product", "fence_pos", "measured_length",
            "reject", "stop", "slash", "evacuate", "reason",
            "id", "_id", "created_at",
        ]
        shown = set()
        for k in priority_keys:
            if k in msg:
                lines.append(f"  {YELLOW}{k:<18}{RESET} {_fmt_value(msg[k], 1)}")
                shown.add(k)

        remaining = [(k, v) for k, v in msg.items() if k not in shown]
        if remaining:
            lines.append(f"  {DIM}── otros campos ──{RESET}")
            for k, v in remaining:
                lines.append(f"  {DIM}{k:<18}{RESET} {_fmt_value(v, 1)}")

    return lines


class BoardsListener(stomp.ConnectionListener):
    def __init__(self, ring: Deque, stats: Dict, max_rows: int, topic_filter: str = "datalogger_product"):
        self._ring   = ring
        self._stats  = stats
        self._max    = max_rows
        self._filter = topic_filter.lower()

    def on_connected(self, frame):
        with _lock:
            self._stats["connected"] = True
            self._stats["connected_at"] = _ts_now()

    def on_disconnected(self):
        with _lock:
            self._stats["connected"] = False

    def on_error(self, frame):
        with _lock:
            self._stats["last_error"] = frame.body[:120]

    def on_message(self, frame):
        received_at = _ts_now()
        topic = frame.headers.get("destination", "?")
        raw   = frame.body or ""

        # Solo mostrar eventos de datalogger_product (lug_id)
        if self._filter not in topic.lower():
            return

        payload = None
        try:
            payload = json.loads(raw)
        except Exception:
            pass

        entry = {
            "received_at": received_at,
            "topic": topic,
            "payload": payload,
            "raw": raw,
        }

        with _lock:
            self._ring.appendleft(entry)
            self._stats["total"] += 1
            self._stats["last_at"] = received_at


def _render_screen(
    ring: Deque,
    stats: Dict,
    topics: list[str],
    max_rows: int,
    host: str,
    port: int,
) -> None:
    _clear()
    connected = stats.get("connected", False)
    conn_status = f"{GREEN}● CONECTADO{RESET}" if connected else f"{RED}● DESCONECTADO{RESET}"
    total      = stats.get("total", 0)
    last_err   = stats.get("last_error", "")
    connected_at = stats.get("connected_at", "--:--:--")

    print(f"{BOLD}{CYAN}════════════════════════  WATCH LUG ID — STOMP  ════════════════════════{RESET}")
    print(
        f" {conn_status}  "
        f"{DIM}host:{RESET} {host}:{port}  "
        f"{DIM}desde:{RESET} {connected_at}  "
        f"{DIM}mensajes:{RESET} {BOLD}{total}{RESET}  "
        f"{DIM}ahora:{RESET} {_ts_now()}"
    )
    print(f" {DIM}topics:{RESET} {', '.join(topics)}")
    if last_err:
        print(f" {RED}[ERROR] {last_err}{RESET}")
    print()

    if not ring:
        print(f"  {DIM}Esperando mensajes…{RESET}")
    else:
        shown = 0
        with _lock:
            items = list(ring)[:max_rows]

        for entry in items:
            frame_lines = _render_frame(
                entry["payload"],
                entry["topic"],
                entry["raw"],
                entry["received_at"],
            )
            for line in frame_lines:
                print(line)
            shown += 1

    print(f"\n{DIM}  Ctrl+C para salir{RESET}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Carrusel STOMP datalogger_product lug_id")
    parser.add_argument("--host",     default="192.168.22.10", help="Host STOMP")
    parser.add_argument("--port",     type=int, default=61613,  help="Puerto STOMP")
    parser.add_argument("--user",     default="tisa",           help="Usuario STOMP")
    parser.add_argument("--password", default="tisa",           help="Password STOMP")
    parser.add_argument("--rows",     type=int, default=10,     help="Mensajes a mostrar")
    parser.add_argument("--interval", type=float, default=0.5,  help="Segundos entre refrescos")
    parser.add_argument(
        "--filter",
        default="datalogger_product",
        help="Substring del topic a filtrar (default: datalogger_product)",
    )
    parser.add_argument(
        "--topic",
        action="append",
        dest="topics",
        default=None,
        help="Topic(s) a suscribir. Default: /exchange/model/#",
    )
    args = parser.parse_args()

    topics = args.topics or ["/exchange/model/#"]

    ring:  Deque = deque(maxlen=args.rows * 3)
    stats: Dict  = {
        "connected":    False,
        "connected_at": "--:--:--",
        "total":        0,
        "last_error":   "",
        "last_at":      "--:--:--",
    }

    listener = BoardsListener(ring, stats, args.rows, topic_filter=args.filter)

    conn = stomp.Connection([(args.host, args.port)], reconnect_attempts_max=10)
    conn.set_listener("boards_watcher", listener)

    print(f"Conectando a {args.host}:{args.port}…")
    try:
        conn.connect(args.user, args.password, wait=True)
    except Exception as e:
        print(f"{RED}No se pudo conectar: {e}{RESET}")
        sys.exit(1)

    for idx, topic in enumerate(topics):
        conn.subscribe(destination=topic, id=f"bw_{idx}", ack="auto")

    try:
        while True:
            _render_screen(ring, stats, topics, args.rows, args.host, args.port)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\n{DIM}Cerrando conexión…{RESET}")
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    main()
