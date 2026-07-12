#!/usr/bin/env python3
"""Carrusel en consola: muestra las últimas N piezas del endpoint /api/history,
refrescando la pantalla en cada ciclo (estilo top/htop).

Uso:
  python scripts/watch_piezas_endpoint.py
  python scripts/watch_piezas_endpoint.py --base-url http://127.0.0.1:8010 --interval 1 --rows 20
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict, List, Set

import requests

# ── Colores ANSI ──────────────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
RED    = "\033[91m"
YELLOW = "\033[93m"
GREEN  = "\033[92m"
CYAN   = "\033[96m"
DIM    = "\033[2m"
BLUE   = "\033[94m"


def _clear() -> None:
    os.system("cls" if os.name == "nt" else "clear")


def _extract_id(doc: Dict[str, Any]) -> str:
    raw = doc.get("_id")
    if isinstance(raw, dict):
        if "$oid" in raw:
            return str(raw.get("$oid"))
        return json.dumps(raw, ensure_ascii=False, sort_keys=True)
    return str(raw)


def _extract_created_at(doc: Dict[str, Any]) -> str:
    value = doc.get("created_at") or doc.get("timestamp")
    if isinstance(value, dict) and "$date" in value:
        date_val = value.get("$date")
        if isinstance(date_val, (int, float)):
            try:
                return datetime.fromtimestamp(float(date_val) / 1000.0).strftime("%H:%M:%S")
            except Exception:
                return str(date_val)[:8]
        return str(date_val)[:8]
    if isinstance(value, (int, float)):
        try:
            ts = float(value)
            if ts > 2_000_000_000:
                ts /= 1000.0
            return datetime.fromtimestamp(ts).strftime("%H:%M:%S")
        except Exception:
            return str(value)
    if isinstance(value, str):
        return value[11:19] if len(value) >= 19 else value
    return "-"


def _extract_sensors(doc: Dict[str, Any]) -> Dict[str, Any]:
    sensors = doc.get("sensors") if isinstance(doc.get("sensors"), dict) else {}

    def sv(key: str) -> Any:
        s = sensors.get(key)
        if isinstance(s, dict):
            return s.get("value")
        return None

    def sm(key: str) -> Any:
        s = sensors.get(key)
        if isinstance(s, dict):
            return s.get("mark_id")
        return None

    length_val = sv("length_sensor") or doc.get("measured_length")
    return {
        "largo_mm":    length_val,
        "ancho_mm":    sv("width_sensor"),
        "espesor_mm":  sv("thickness_sensor"),
        "humedad_id":  sm("humidity_sensor") or sm("moisture_sensor"),
        "grado_id":    sm("grading_sensor"),
    }


def _extract_product_name(doc: Dict[str, Any]) -> str:
    p = doc.get("product")
    if isinstance(p, dict) and p.get("name"):
        return str(p["name"])
    return doc.get("display_name") or "-"


def _row_color(doc: Dict[str, Any]) -> str:
    if doc.get("reject"):
        return RED
    if doc.get("stop"):
        return YELLOW
    return RESET


def _fmt(val: Any, width: int, align: str = "<") -> str:
    s = "-" if val is None else str(val)
    return f"{s:{align}{width}}"


HEADER_COLS = [
    ("Hora",      8),
    ("Producto",  22),
    ("Bin",       4),
    ("Largo",     6),
    ("Ancho",     6),
    ("Espesor",   8),
    ("Hum",       4),
    ("Grado",     6),
    ("Rej",       4),
    ("Stop",      5),
]


def _render_header() -> str:
    cells = [_fmt(name, w) for name, w in HEADER_COLS]
    line  = "  ".join(cells)
    sep   = "─" * len(line)
    return f"{BOLD}{CYAN}{line}{RESET}\n{DIM}{sep}{RESET}"


def _render_row(doc: Dict[str, Any]) -> str:
    t        = _extract_created_at(doc)
    product  = _extract_product_name(doc)
    sens     = _extract_sensors(doc)
    bin_id   = doc.get("bin_id")
    reject   = "SI" if doc.get("reject") else "no"
    stop_v   = "SI" if doc.get("stop") else "no"
    color    = _row_color(doc)

    values = [
        _fmt(t,                     HEADER_COLS[0][1]),
        _fmt(product,               HEADER_COLS[1][1]),
        _fmt(bin_id,                HEADER_COLS[2][1]),
        _fmt(sens["largo_mm"],      HEADER_COLS[3][1]),
        _fmt(sens["ancho_mm"],      HEADER_COLS[4][1]),
        _fmt(sens["espesor_mm"],    HEADER_COLS[5][1]),
        _fmt(sens["humedad_id"],    HEADER_COLS[6][1]),
        _fmt(sens["grado_id"],      HEADER_COLS[7][1]),
        _fmt(reject,                HEADER_COLS[8][1]),
        _fmt(stop_v,                HEADER_COLS[9][1]),
    ]
    return f"{color}{'  '.join(values)}{RESET}"


def watch(base_url: str, interval: float, days: int, timeout: float, rows: int) -> None:
    endpoint  = f"{base_url.rstrip('/')}/api/history"
    seen_ids: Set[str]                  = set()
    carousel: Deque[Dict[str, Any]]     = deque(maxlen=rows)
    total_seen  = 0
    last_update = "-"
    status_msg  = "Conectando..."

    while True:
        try:
            response = requests.get(endpoint, params={"days": days}, timeout=timeout)
            response.raise_for_status()
            data: List[Any] = response.json()

            if not isinstance(data, list):
                status_msg = f"Respuesta inesperada: {type(data).__name__}"
            else:
                new_count = 0
                for doc in reversed(data):   # API devuelve desc; reversed = cronológico
                    if not isinstance(doc, dict):
                        continue
                    pid = _extract_id(doc)
                    if pid in seen_ids:
                        continue
                    seen_ids.add(pid)
                    carousel.append(doc)
                    total_seen += 1
                    new_count  += 1

                last_update = datetime.now().strftime("%H:%M:%S")
                status_msg  = (
                    f"{GREEN}+{new_count} nuevas{RESET}" if new_count
                    else f"{DIM}sin cambios{RESET}"
                )

        except KeyboardInterrupt:
            _clear()
            print("Monitor detenido.")
            return
        except requests.RequestException as exc:
            status_msg = f"{RED}HTTP error: {exc}{RESET}"
        except Exception as exc:
            status_msg = f"{RED}Error: {exc}{RESET}"

        # ── Renderizar pantalla ───────────────────────────────────────────────
        _clear()
        print(f"{BOLD}{BLUE}╔══ CARRUSEL PIEZAS ══ {base_url} ══╗{RESET}")
        print(f"  Actualizado: {last_update}  |  Total vistas: {total_seen}"
              f"  |  Mostrando últimas: {len(carousel)}/{rows}  |  {status_msg}")
        print()
        print(_render_header())
        for doc in carousel:
            print(_render_row(doc))
        print(f"\n{DIM}  Intervalo {interval}s  ·  Ctrl+C para salir{RESET}")

        time.sleep(interval)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Carrusel de piezas en consola")
    parser.add_argument("--base-url", default="http://127.0.0.1:8010", help="Base URL del backend")
    parser.add_argument("--interval", type=float, default=0.5, help="Segundos entre refrescos")
    parser.add_argument("--days",     type=int,   default=1,   help="Ventana en días para /api/history")
    parser.add_argument("--timeout",  type=float, default=10.0, help="Timeout HTTP")
    parser.add_argument("--rows",     type=int,   default=20,  help="Número de piezas a mostrar")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    watch(
        base_url=args.base_url,
        interval=max(0.1, args.interval),
        days=max(1, args.days),
        timeout=max(0.5, args.timeout),
        rows=max(5, args.rows),
    )
