#!/usr/bin/env python3
"""Descubre tags/campos disponibles desde eventos STOMP de DryMill/TISA.

Uso rapido:
  python scripts/discover_stomp_tags.py --host 192.168.22.10 --seconds 60

Salida:
- Resumen por topic y cantidad de mensajes
- Inventario de campos (path tipo dot.notation) con frecuencia
- JSON de reporte opcional para auditoria
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from collections import Counter
from datetime import datetime
from typing import Any, Dict, Iterable, Tuple

try:
    import stomp
except ImportError:
    print("ERROR: Falta dependencia stomp.py. Instalar con: pip install stomp.py")
    sys.exit(1)


DEFAULT_TOPICS = [
    "/exchange/model/board.new",
    "/exchange/model/piece.new",
    "/topic/pieces",
    "/topic/dry_mill.pieces",
    "/exchange/model/datalogger_product.*.create",
]


def flatten_paths(obj: Any, prefix: str = "") -> Iterable[Tuple[str, Any]]:
    """Aplana un JSON a rutas dot.notation para inventariar campos."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            yield from flatten_paths(v, path)
    elif isinstance(obj, list):
        path = f"{prefix}[]" if prefix else "[]"
        yield (path, f"list[{len(obj)}]")
        for item in obj:
            yield from flatten_paths(item, path)
    else:
        yield (prefix or "$", obj)


class DiscoveryListener(stomp.ConnectionListener):
    def __init__(self, filter_text: str = ""):
        self.filter_text = filter_text.lower().strip()
        self.lock = threading.Lock()
        self.total_msgs = 0
        self.bad_json = 0
        self.last_error = ""
        self.by_topic = Counter()
        self.path_count = Counter()
        self.path_types: Dict[str, Counter] = {}

    def on_error(self, frame):
        with self.lock:
            self.last_error = (frame.body or "")[:300]

    def on_message(self, frame):
        destination = frame.headers.get("destination", "?")
        if self.filter_text and self.filter_text not in destination.lower():
            return

        with self.lock:
            self.total_msgs += 1
            self.by_topic[destination] += 1

        body = frame.body or ""
        try:
            payload = json.loads(body)
        except Exception:
            with self.lock:
                self.bad_json += 1
            return

        local_count = Counter()
        local_types: Dict[str, Counter] = {}

        for path, value in flatten_paths(payload):
            local_count[path] += 1
            t = type(value).__name__
            if path not in local_types:
                local_types[path] = Counter()
            local_types[path][t] += 1

        with self.lock:
            self.path_count.update(local_count)
            for p, ct in local_types.items():
                if p not in self.path_types:
                    self.path_types[p] = Counter()
                self.path_types[p].update(ct)


def render_report(listener: DiscoveryListener, seconds: int) -> Dict[str, Any]:
    with listener.lock:
        total = listener.total_msgs
        bad_json = listener.bad_json
        by_topic = listener.by_topic.copy()
        path_count = listener.path_count.copy()
        path_types = {k: v.copy() for k, v in listener.path_types.items()}
        last_error = listener.last_error

    top_paths = path_count.most_common(200)

    report = {
        "timestamp": datetime.now().isoformat(),
        "window_seconds": seconds,
        "messages_total": total,
        "messages_bad_json": bad_json,
        "last_error": last_error,
        "topics": dict(by_topic),
        "fields": [
            {
                "path": path,
                "seen": seen,
                "presence_pct": round((seen / total) * 100, 2) if total else 0.0,
                "types": dict(path_types.get(path, {})),
            }
            for path, seen in top_paths
        ],
    }
    return report


def print_report(report: Dict[str, Any]) -> None:
    print("\n=== DIAGNOSTICO STOMP/TAGS ===")
    print(f"Ventana: {report['window_seconds']} s")
    print(f"Mensajes totales: {report['messages_total']}")
    print(f"Mensajes no JSON: {report['messages_bad_json']}")

    if report.get("last_error"):
        print(f"Ultimo error broker: {report['last_error']}")

    print("\nTopics detectados:")
    for topic, count in sorted(report["topics"].items(), key=lambda x: x[1], reverse=True):
        print(f"- {topic}: {count}")

    print("\nCampos/tag paths (top 60):")
    for row in report["fields"][:60]:
        types = ", ".join(f"{k}:{v}" for k, v in row["types"].items())
        print(f"- {row['path']}: seen={row['seen']} ({row['presence_pct']}%), types=[{types}]")


def main() -> int:
    parser = argparse.ArgumentParser(description="Descubre tags/campos disponibles desde STOMP")
    parser.add_argument("--host", default="192.168.22.10", help="Host STOMP")
    parser.add_argument("--port", type=int, default=61613, help="Puerto STOMP")
    parser.add_argument("--user", default="tisa", help="Usuario STOMP")
    parser.add_argument("--password", default="tisa", help="Password STOMP")
    parser.add_argument("--seconds", type=int, default=60, help="Ventana de captura en segundos")
    parser.add_argument("--topic", action="append", default=[], help="Topic destino (repetible)")
    parser.add_argument("--filter", default="", help="Filtro de texto en destination")
    parser.add_argument("--out", default="", help="Archivo JSON de salida (opcional)")
    args = parser.parse_args()

    topics = args.topic if args.topic else DEFAULT_TOPICS

    listener = DiscoveryListener(filter_text=args.filter)
    conn = stomp.Connection([(args.host, args.port)], timeout=5)
    conn.set_listener("discover", listener)

    print(f"Conectando a {args.host}:{args.port} ...")
    conn.connect(args.user, args.password, wait=True)

    for idx, topic in enumerate(topics, start=1):
        conn.subscribe(destination=topic, id=idx, ack="auto")
    print("Suscrito a:")
    for t in topics:
        print(f"- {t}")

    end_at = time.time() + max(1, args.seconds)
    while time.time() < end_at:
        time.sleep(0.5)

    try:
        conn.disconnect()
    except Exception:
        pass

    report = render_report(listener, args.seconds)
    print_report(report)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"\nReporte guardado en: {args.out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
