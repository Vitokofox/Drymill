#!/usr/bin/env python3
"""Velocidad de línea en tiempo real vía STOMP.

Mide el intervalo entre eventos /exchange/model/datalogger_product.*.create
y calcula lpm instantáneo + promedios de 1 min, 5 min y 10 min.
No requiere MongoDB ni el backend.

Uso:
  python scripts/watch_velocidad_stomp.py
  python scripts/watch_velocidad_stomp.py --host 192.168.22.10 --ventana 60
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
from typing import Deque, Dict, List, Optional

try:
    import stomp
except ImportError:
    print("ERROR: Instale stomp.py:  pip install stomp.py")
    sys.exit(1)

# ── Colores ANSI ──────────────────────────────────────────────────────────────
RESET   = "\033[0m"
BOLD    = "\033[1m"
RED     = "\033[91m"
YELLOW  = "\033[93m"
GREEN   = "\033[92m"
CYAN    = "\033[96m"
BLUE    = "\033[94m"
MAGENTA = "\033[95m"
DIM     = "\033[2m"
WHITE   = "\033[97m"

# ── Estado compartido ─────────────────────────────────────────────────────────
_lock = threading.Lock()

# Timestamps de llegada de cada pieza (segundos desde epoch, float)
_piece_times: Deque[float] = deque(maxlen=2000)

# Últimas piezas para la tabla de visualización
_last_pieces: Deque[Dict] = deque(maxlen=30)

_stats: Dict = {
    "connected":    False,
    "connected_at": None,
    "total":        0,
    "last_at":      None,
    "last_error":   "",
    "topic_filter": "",
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _clear() -> None:
    os.system("cls" if os.name == "nt" else "clear")


def _ts_now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _lpm_window(seconds: int) -> Optional[float]:
    """Piezas/min en la ventana de `seconds` segundos: 60 / (seconds / count)."""
    now = time.monotonic()
    with _lock:
        times = list(_piece_times)
    cutoff = now - seconds
    count = sum(1 for t in times if t >= cutoff)
    if count == 0:
        return None
    avg_interval = seconds / count  # segundos promedio entre piezas en la ventana
    return 60.0 / avg_interval


def _last_interval_sec() -> Optional[float]:
    """Segundos entre las dos últimas piezas."""
    with _lock:
        times = list(_piece_times)
    if len(times) < 2:
        return None
    return times[-1] - times[-2]


def _count_window(seconds: int) -> int:
    """Cantidad de piezas registradas en los últimos `seconds` segundos."""
    now = time.monotonic()
    with _lock:
        times = list(_piece_times)
    cutoff = now - seconds
    return sum(1 for t in times if t >= cutoff)


def _instant_lpm_from_interval() -> Optional[float]:
    """Velocidad instantánea como 60 / intervalo_entre_piezas."""
    gap = _last_interval_sec()
    if gap is None or gap <= 0:
        return None
    return 60.0 / gap


def _bar(value: float, target: float, width: int = 28) -> str:
    pct   = min(value / target, 1.0) if target > 0 else 0.0
    filled = int(pct * width)
    empty  = width - filled
    if pct >= 0.90:
        color = GREEN
    elif pct >= 0.70:
        color = YELLOW
    else:
        color = RED
    return f"{color}{'█' * filled}{DIM}{'░' * empty}{RESET}"


def _fmt_lpm(value: Optional[float]) -> str:
    if value is None:
        return f"{DIM}  ---  {RESET}"
    color = GREEN if value >= 100 else (YELLOW if value >= 70 else RED)
    return f"{color}{BOLD}{value:6.1f}{RESET} {DIM}lpm{RESET}"


def _extract_piece_info(body: str) -> Dict:
    """Extrae campos relevantes del payload JSON de la pieza."""
    info: Dict = {}
    try:
        doc = json.loads(body)
        info["producto"] = (
            (doc.get("product") or {}).get("name")
            or doc.get("product_name")
            or "---"
        )
        info["bin_id"]    = doc.get("bin_id", "?")
        info["lug_id"]    = doc.get("lug_id", "?")
        info["reject"]    = doc.get("reject", False)
        info["stop"]      = doc.get("stop", False)
        s = doc.get("sensors") or {}
        info["espesor"]  = (s.get("thickness_sensor") or {}).get("value", "?")
        info["ancho"]    = (s.get("width_sensor") or {}).get("value", "?")
        info["largo"]    = (
            doc.get("measured_length")
            or (s.get("length_sensor") or {}).get("value")
            or "?"
        )
    except Exception:
        info["producto"] = "---"
    return info


# ── Listener STOMP ────────────────────────────────────────────────────────────

class VelocidadListener(stomp.ConnectionListener):
    def __init__(self, topic_filter: str):
        self._filter = topic_filter.lower() if topic_filter else "datalogger_product"

    def on_connected(self, frame):
        with _lock:
            _stats["connected"]    = True
            _stats["connected_at"] = datetime.now()

    def on_disconnected(self):
        with _lock:
            _stats["connected"] = False

    def on_error(self, frame):
        with _lock:
            _stats["last_error"] = (frame.body or "")[:120]

    def on_message(self, frame):
        destination = frame.headers.get("destination", "")
        # Solo contar eventos de piezas nuevas
        if self._filter not in destination.lower():
            return

        now_mono  = time.monotonic()
        now_wall  = datetime.now()
        piece_info = _extract_piece_info(frame.body or "")
        piece_info["hora"] = now_wall.strftime("%H:%M:%S")
        piece_info["dest"] = destination

        with _lock:
            _piece_times.append(now_mono)
            _last_pieces.appendleft(piece_info)
            _stats["total"]   += 1
            _stats["last_at"] = now_wall


# ── Renderizado ───────────────────────────────────────────────────────────────

def _render(target_lpm: float, n_rows: int, host: str, port: int) -> None:
    _clear()

    connected    = _stats.get("connected", False)
    total        = _stats.get("total", 0)
    conn_at      = _stats.get("connected_at")
    last_at      = _stats.get("last_at")
    last_err     = _stats.get("last_error", "")

    conn_str = f"{GREEN}● CONECTADO{RESET}" if connected else f"{RED}● DESCONECTADO{RESET}"
    conn_since = conn_at.strftime("%H:%M:%S") if conn_at else "--:--:--"
    last_str   = last_at.strftime("%H:%M:%S") if last_at else "--:--:--"

    lpm_inst  = _instant_lpm_from_interval()
    lpm_5    = _lpm_window(300)
    lpm_10   = _lpm_window(600)
    gap      = _last_interval_sec()
    gap_str  = f"{gap:.2f} s" if gap is not None else "---"
    cnt_1min = _count_window(60)

    # ── Encabezado ──
    print(f"{BOLD}{CYAN}══════════════════  VELOCIDAD DE LÍNEA — STOMP  ══════════════════{RESET}")
    print(
        f" {conn_str}  "
        f"{DIM}host:{RESET} {host}:{port}  "
        f"{DIM}desde:{RESET} {conn_since}  "
        f"{DIM}última pieza:{RESET} {last_str}  "
        f"{DIM}total:{RESET} {BOLD}{total}{RESET}"
    )
    if last_err:
        print(f" {RED}[ERROR] {last_err}{RESET}")
    print()

    # ── Panel de velocidad ──
    print(f" {BOLD}VELOCIDAD DE LÍNEA{RESET}                       {DIM}(objetivo: {target_lpm} lpm){RESET}")
    print(f" {'─' * 62}")

    def row(label: str, value: Optional[float]) -> None:
        bar   = _bar(value or 0, target_lpm) if value is not None else " " * 28
        txt   = _fmt_lpm(value)
        print(f"  {BOLD}{label:<12}{RESET}  {txt}   {bar}")

    row("Instantánea", lpm_inst)
    row("Prom. 5 min",  lpm_5)
    row("Prom. 10 min", lpm_10)
    print(f"  {DIM}{'Últ. intervalo':<12}  {gap_str:>9}   (seg entre piezas){RESET}")
    print(f"  {DIM}{'Piezas / 1 min':<12}  {RESET}{BOLD}{cnt_1min:>6}{RESET} {DIM}piezas en el último minuto móvil{RESET}")
    print()

    # ── Historial de piezas ──
    print(f" {BOLD}ÚLTIMAS PIEZAS RECIBIDAS{RESET}")
    hdr = (
        f"  {BOLD}{CYAN}{'HORA':^8}  {'PRODUCTO':<28}  "
        f"{'BIN':^4}  {'LUG':^4}  "
        f"{'ESP':^4}  {'ANCHO':^5}  {'LARGO':^6}  {'EST':^4}{RESET}"
    )
    print(hdr)
    print(f"  {DIM}{'─' * 72}{RESET}")

    with _lock:
        pieces = list(_last_pieces)[:n_rows]

    for p in pieces:
        reject = p.get("reject", False)
        stop   = p.get("stop", False)
        if stop:
            row_color = RED
            estado = "STOP"
        elif reject:
            row_color = YELLOW
            estado = "REJ"
        else:
            row_color = RESET
            estado = "OK "

        producto = str(p.get("producto") or "---")[:28]
        print(
            f"  {row_color}"
            f"{p.get('hora','--:--:--'):^8}  "
            f"{producto:<28}  "
            f"{str(p.get('bin_id','?')):^4}  "
            f"{str(p.get('lug_id','?')):^4}  "
            f"{str(p.get('espesor','?')):^4}  "
            f"{str(p.get('ancho','?')):^5}  "
            f"{str(p.get('largo','?')):^6}  "
            f"{estado:^4}"
            f"{RESET}"
        )

    print(f"\n{DIM}  Ctrl+C para salir{RESET}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Velocidad de línea vía STOMP")
    parser.add_argument("--host",     default="192.168.22.10", help="Host broker STOMP")
    parser.add_argument("--port",     type=int, default=61613,  help="Puerto STOMP")
    parser.add_argument("--user",     default="tisa",           help="Usuario STOMP")
    parser.add_argument("--password", default="tisa",           help="Contraseña STOMP")
    parser.add_argument("--target",   type=float, default=120.0,help="lpm objetivo (barra de referencia)")
    parser.add_argument("--interval", type=float, default=0.5,  help="Segundos entre refrescos de pantalla")
    parser.add_argument("--rows",     type=int,   default=15,   help="Filas de historial de piezas")
    parser.add_argument(
        "--filter",
        default="datalogger_product",
        help="Substring del topic a contar como pieza (default: datalogger_product)",
    )
    args = parser.parse_args()

    listener = VelocidadListener(topic_filter=args.filter)

    conn = stomp.Connection(
        [(args.host, args.port)],
        reconnect_attempts_max=20,
        reconnect_sleep_initial=1.0,
        reconnect_sleep_max=10.0,
    )
    conn.set_listener("vel_listener", listener)

    print(f"Conectando a {args.host}:{args.port}…")
    try:
        conn.connect(args.user, args.password, wait=True)
    except Exception as e:
        print(f"{RED}No se pudo conectar: {e}{RESET}")
        sys.exit(1)

    # Suscribir al wildcard para capturar todos los datalogger_product.*
    conn.subscribe(destination="/exchange/model/#", id="vel_all", ack="auto")

    print(f"Suscrito a /exchange/model/#  (filtrando: '{args.filter}')")
    time.sleep(0.3)

    try:
        while True:
            _render(
                target_lpm=args.target,
                n_rows=args.rows,
                host=args.host,
                port=args.port,
            )
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\n{DIM}Cerrando…{RESET}")
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    main()
