import time
import json
import random
import argparse
from datetime import datetime
from urllib import request as urlrequest

def post_snapshot(push_url: str, api_key: str, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urlrequest.Request(push_url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("X-API-Key", api_key)
    with urlrequest.urlopen(req, timeout=3.0) as resp:
        if int(getattr(resp, "status", 200)) >= 400:
            raise RuntimeError(f"HTTP {getattr(resp, 'status', 0)}")

def main():
    parser = argparse.ArgumentParser(description="Simulador de PLC (Lug Counter) para pruebas Offline")
    parser.add_argument("--push-url", default="http://127.0.0.1:8000/api/speed/lug-counter-snapshot", help="URL del endpoint de snapshot")
    parser.add_argument("--api-key", default="", help="Clave API (opcional)")
    parser.add_argument("--interval", type=int, default=5, help="Intervalo de envío en segundos")
    parser.add_argument("--speed-lpm", type=float, default=120.0, help="Velocidad simulada en LPM")
    parser.add_argument("--fill-rate", type=float, default=90.0, help="Porcentaje de llenado base (0-100)")
    args = parser.parse_args()

    print("=== MOCK PLC SIMULATOR FOR TESTING ===")
    print(f"URL de destino: {args.push_url}")
    print(f"Intervalo: {args.interval} segundos")
    print(f"Velocidad base: {args.speed_lpm} LPM")
    print(f"Llenado base: {args.fill_rate}%")
    print("---------------------------------------")

    bmw_total = 10000.0
    bmr_total = 11000.0
    last_time = time.time()

    while True:
        try:
            now = time.time()
            elapsed_minutes = (now - last_time) / 60.0
            last_time = now

            # Simular variaciones en velocidad y estado operacional
            loader_operational = random.random() > 0.05  # 5% probabilidad de parada
            current_speed = args.speed_lpm if loader_operational else 0.0
            
            # Si corre, fluctúa levemente
            if loader_operational:
                current_speed += random.uniform(-5.0, 5.0)
                current_speed = max(10.0, current_speed)

            # Calcular incrementos
            delta_bmr = current_speed * elapsed_minutes
            # Llenado fluctúa alrededor de fill_rate
            current_fill = args.fill_rate + random.uniform(-4.0, 4.0)
            current_fill = max(0.0, min(100.0, current_fill))
            delta_bmw = delta_bmr * (current_fill / 100.0)

            # Acumular
            bmr_total += delta_bmr
            bmw_total += delta_bmw

            payload = {
                "captured_at": datetime.now().isoformat(),
                "source": "plc_simulator",
                "plc_ip": "127.0.0.1",
                "bmw_total": int(round(bmw_total)),
                "bmr_total": int(round(bmr_total)),
                "loader_operational": loader_operational,
                "speed_set_lpm": float(round(current_speed, 1))
            }

            post_snapshot(args.push_url, args.api_key, payload)
            
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Snapshot enviado: "
                  f"BMW={payload['bmw_total']} (Llenos) | BMR={payload['bmr_total']} (Totales) | "
                  f"Vel={payload['speed_set_lpm']:.1f} LPM | Operativo={loader_operational}")

        except Exception as e:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Error al enviar snapshot de PLC: {e}")

        time.sleep(args.interval)

if __name__ == "__main__":
    main()
