#!/usr/bin/env python3
"""Monitor PLC para velocidad programada y velocidad/piezas reales por LugData.

Fuente PLC (ControlLogix):
- Velocidad programada: Program:Cadena.VelocidadSeteadaLinea
- Datos reales: BMW_LugData y/o BMR_LugData
- Estado lug loader: LL_Vfd_LoaderLongTfr

Regla operacional usada para reales:
- Se considera 1 pieza real cuando cambia BMW_LugData.LugId o BMW_LugData.TransactionNo.
- Velocidad real (LPM) = piezas/min en ventana movil.
- Como respaldo, tambien se calcula metrica equivalente para BMR_LugData.
- Si el lug loader esta detenido, las velocidades quedan congeladas (no cambian)
    hasta que vuelva operativo.

Uso:
  e:/Drymill_2.0/.venv/Scripts/python.exe scripts/watch_plc_speed_lug.py
  e:/Drymill_2.0/.venv/Scripts/python.exe scripts/watch_plc_speed_lug.py --ip 192.168.2.10 --slot 0 --window-sec 60
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from urllib import request as urlrequest
from typing import Deque, Optional

from pycomm3 import LogixDriver


@dataclass
class PieceState:
    last_lug_id: Optional[int] = None
    last_tx: Optional[int] = None
    piece_count_total: int = 0


class RollingPieces:
    def __init__(self, window_sec: int) -> None:
        self.window_sec = max(5, int(window_sec))
        self.events: Deque[float] = deque(maxlen=20000)

    def add_event(self, ts: float) -> None:
        self.events.append(ts)
        self._trim(ts)

    def _trim(self, now_ts: float) -> None:
        cutoff = now_ts - self.window_sec
        while self.events and self.events[0] < cutoff:
            self.events.popleft()

    def lpm(self, now_ts: float) -> float:
        self._trim(now_ts)
        return (len(self.events) * 60.0) / float(self.window_sec)


def safe_int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def clear() -> None:
    import os

    os.system("cls" if os.name == "nt" else "clear")


def read_value(plc: LogixDriver, tag: str):
    res = plc.read(tag)
    return res.value, res.error


def post_snapshot(push_url: str, api_key: str, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urlrequest.Request(push_url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("X-API-Key", api_key)
    with urlrequest.urlopen(req, timeout=3.0) as resp:
        if int(getattr(resp, "status", 200)) >= 400:
            raise RuntimeError(f"HTTP {getattr(resp, 'status', 0)}")


def resolve_speed_tag(plc: LogixDriver, preferred_tag: str) -> str:
    """Elige el primer tag de velocidad legible en este PLC."""
    candidates = [
        preferred_tag,
        "Axis_Maestro_Control_Velocidad_Entrada",
        "_Vel_1",
        "M_103M1_Entrada_Vel",
        "M_744M1_Entrada_Vel",
        "Tablas_Cepilla_Vel",
    ]

    for t in candidates:
        try:
            v, err = read_value(plc, t)
            if err is None and isinstance(v, (int, float)):
                return t
        except Exception:
            continue
    return preferred_tag


def is_loader_operational(value) -> bool:
    """Interpreta el tag de estado del lug loader.

    Convencion operacional aplicada:
    - bool: True=operativo, False=detenido
    - numerico: >0 operativo, <=0 detenido
    - otro tipo: se considera operativo para no bloquear por parseo ambiguo
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value) > 0.0
    return True


def detect_piece_bmw(data: dict, st: PieceState) -> bool:
    lug = safe_int((data or {}).get("LugId"), -1)
    tx = safe_int((data or {}).get("TransactionNo"), -1)

    changed = False
    if st.last_lug_id is None:
        changed = False
    else:
        changed = (lug != st.last_lug_id) or (tx != st.last_tx and tx >= 0)

    st.last_lug_id = lug
    st.last_tx = tx
    if changed:
        st.piece_count_total += 1
    return changed


def detect_piece_bmr(data: dict, st: PieceState) -> bool:
    lug = safe_int((data or {}).get("LugId"), -1)
    tx = safe_int((data or {}).get("TransactionNo"), -1)

    changed = False
    if st.last_lug_id is None:
        changed = False
    else:
        changed = (lug != st.last_lug_id) or (tx != st.last_tx and tx >= 0)

    st.last_lug_id = lug
    st.last_tx = tx
    if changed:
        st.piece_count_total += 1
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(description="Monitor PLC velocidad y piezas reales con LugData")
    ap.add_argument("--ip", default="192.168.2.10", help="IP del PLC")
    ap.add_argument("--slot", type=int, default=0, help="Slot del CPU en el rack ControlLogix")
    ap.add_argument("--scan-ms", type=int, default=200, help="Periodo de lectura (ms)")
    ap.add_argument("--window-sec", type=int, default=60, help="Ventana movil para LPM real")
    ap.add_argument("--duration-sec", type=int, default=0, help="Duracion de corrida (0 = infinito)")
    ap.add_argument(
        "--tag-speed",
        default="Axis_Maestro_Control_Velocidad_Entrada",
        help="Tag de velocidad programada/referencia",
    )
    ap.add_argument(
        "--tag-loader-state",
        default="LL_Vfd_LoaderLongTfr",
        help="Tag de estado lug loader (detenido/operativo)",
    )
    ap.add_argument("--tag-bmw", default="BMW_LugData", help="Tag estructura BMW")
    ap.add_argument("--tag-bmr", default="BMR_LugData", help="Tag estructura BMR")
    ap.add_argument(
        "--push-url",
        default="",
        help="URL backend para registrar snapshot (ej: http://127.0.0.1:8000/api/speed/lug-counter-snapshot)",
    )
    ap.add_argument("--api-key", default="", help="X-API-Key para endpoint backend (opcional)")
    ap.add_argument("--push-every-sec", type=int, default=5, help="Cadencia de push al backend en segundos")
    args = ap.parse_args()

    path = f"{args.ip}/{args.slot}"
    period = max(0.05, args.scan_ms / 1000.0)

    bmw_state = PieceState()
    bmr_state = PieceState()
    bmw_roll = RollingPieces(args.window_sec)
    bmr_roll = RollingPieces(args.window_sec)

    speed_samples: Deque[float] = deque(maxlen=120)

    # Velocidades mostradas en UI terminal (se congelan cuando el loader se detiene).
    disp_speed_prog = 0.0
    disp_lpm_bmw = 0.0
    disp_lpm_bmr = 0.0

    started = time.monotonic()
    last_push_at = 0.0
    speed_tag = args.tag_speed

    while True:
        try:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Intentando conectar al PLC en {path}...")
            with LogixDriver(path, init_program_tags=False) as plc:
                if not plc.connected:
                    print(f"Conexión no establecida con {path}. Reintentando en 5s...")
                    if args.push_url:
                        try:
                            post_snapshot(args.push_url, args.api_key, {
                                "captured_at": datetime.now().isoformat(),
                                "source": "plc_watch_lugdata",
                                "plc_ip": args.ip,
                                "bmw_total": int(bmw_state.piece_count_total),
                                "bmr_total": int(bmr_state.piece_count_total),
                                "loader_operational": False,
                                "speed_set_lpm": 0.0,
                                "tag_bmw": args.tag_bmw,
                                "tag_bmr": args.tag_bmr,
                                "tag_loader_state": args.tag_loader_state,
                                "comm_error": "Disconnected"
                            })
                        except Exception:
                            pass
                    time.sleep(5)
                    continue

                print(f"[{datetime.now().strftime('%H:%M:%S')}] Conectado exitosamente al PLC en {path}.")
                speed_tag = resolve_speed_tag(plc, args.tag_speed)

                while True:
                    now = time.monotonic()

                    speed_set, speed_err = read_value(plc, speed_tag)
                    bmw_val, bmw_err = read_value(plc, args.tag_bmw)
                    bmr_val, bmr_err = read_value(plc, args.tag_bmr)
                    loader_val, loader_err = read_value(plc, args.tag_loader_state)
                    loader_operational = is_loader_operational(loader_val) if loader_err is None else False

                    # Si hay fallas en todas las lecturas de tags clave, asumimos pérdida de enlace
                    if speed_err is not None and bmw_err is not None and bmr_err is not None:
                        raise RuntimeError("Fallas de lectura consecutivas (posible desconexión física).")

                    if speed_err is None and speed_set is not None:
                        try:
                            speed_samples.append(float(speed_set))
                        except Exception:
                            pass

                    if bmw_err is None and isinstance(bmw_val, dict):
                        if detect_piece_bmw(bmw_val, bmw_state):
                            bmw_roll.add_event(now)

                    if bmr_err is None and isinstance(bmr_val, dict):
                        if detect_piece_bmr(bmr_val, bmr_state):
                            bmr_roll.add_event(now)

                    speed_prog = (statistics.fmean(speed_samples) if speed_samples else 0.0)
                    lpm_bmw = bmw_roll.lpm(now)
                    lpm_bmr = bmr_roll.lpm(now)

                    if loader_operational:
                        disp_speed_prog = speed_prog
                        disp_lpm_bmw = lpm_bmw
                        disp_lpm_bmr = lpm_bmr
                    elif disp_speed_prog == 0.0 and disp_lpm_bmw == 0.0 and disp_lpm_bmr == 0.0:
                        disp_speed_prog = speed_prog
                        disp_lpm_bmw = lpm_bmw
                        disp_lpm_bmr = lpm_bmr

                    if args.push_url:
                        push_every = max(1, int(args.push_every_sec))
                        if (now - last_push_at) >= push_every:
                            payload = {
                                "captured_at": datetime.now().isoformat(),
                                "source": "plc_watch_lugdata",
                                "plc_ip": args.ip,
                                "bmw_total": int(bmw_state.piece_count_total),
                                "bmr_total": int(bmr_state.piece_count_total),
                                "loader_operational": bool(loader_operational),
                                "speed_set_lpm": float(speed_prog),
                                "tag_bmw": args.tag_bmw,
                                "tag_bmr": args.tag_bmr,
                                "tag_loader_state": args.tag_loader_state,
                            }
                            try:
                                post_snapshot(args.push_url, args.api_key, payload)
                                last_push_at = now
                            except Exception:
                                pass

                    clear()
                    print("=== DRYMILL PLC SPEED MONITOR ===")
                    print(f"Hora: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                    print(f"PLC: {path} (Conectado)")
                    print()
                    print("Tags")
                    print(f"- Programada: {speed_tag}  err={speed_err}")
                    print(f"- BMW: {args.tag_bmw}  err={bmw_err}")
                    print(f"- BMR: {args.tag_bmr}  err={bmr_err}")
                    print(f"- Loader: {args.tag_loader_state}={loader_val}  err={loader_err}")
                    print()
                    print("Velocidades")
                    freeze_txt = "NO" if loader_operational else "SI (loader detenido)"
                    print(f"- Congelamiento activo: {freeze_txt}")
                    print(f"- Velocidad programada (mostrada): {disp_speed_prog:.2f} LPM")
                    print(f"- Velocidad real BMW (mostrada): {disp_lpm_bmw:.2f} LPM")
                    print(f"- Velocidad real BMR (mostrada): {disp_lpm_bmr:.2f} LPM")
                    print()
                    print("Piezas reales")
                    print(f"- Piezas reales BMW (acum): {bmw_state.piece_count_total}")
                    print(f"- Piezas reales BMR (acum): {bmr_state.piece_count_total}")

                    if isinstance(bmw_val, dict):
                        print()
                        print("BMW snapshot")
                        print(
                            f"- LugId={safe_int(bmw_val.get('LugId'), -1)} "
                            f"Tx={safe_int(bmw_val.get('TransactionNo'), -1)} "
                            f"BoardId={safe_int(bmw_val.get('BoardId'), -1)} "
                            f"Len={safe_int(bmw_val.get('LengthMeas'), -1)}"
                        )

                    if isinstance(bmr_val, dict):
                        print("BMR snapshot")
                        print(
                            f"- LugId={safe_int(bmr_val.get('LugId'), -1)} "
                            f"Tx={safe_int(bmr_val.get('TransactionNo'), -1)} "
                            f"LineNo={safe_int(bmr_val.get('LineNo'), -1)}"
                        )

                    if args.duration_sec > 0 and (now - started) >= args.duration_sec:
                        return 0

                    time.sleep(period)

        except Exception as ex:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Falla de comunicación con el PLC: {ex}")
            print("Reintentando conexión en 5 segundos...")
            if args.push_url:
                try:
                    post_snapshot(args.push_url, args.api_key, {
                        "captured_at": datetime.now().isoformat(),
                        "source": "plc_watch_lugdata",
                        "plc_ip": args.ip,
                        "bmw_total": int(bmw_state.piece_count_total),
                        "bmr_total": int(bmr_state.piece_count_total),
                        "loader_operational": False,
                        "speed_set_lpm": 0.0,
                        "tag_bmw": args.tag_bmw,
                        "tag_bmr": args.tag_bmr,
                        "tag_loader_state": args.tag_loader_state,
                        "comm_error": str(ex)
                    })
                except Exception:
                    pass
            time.sleep(5)

        if args.duration_sec > 0 and (time.monotonic() - started) >= args.duration_sec:
            break

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
