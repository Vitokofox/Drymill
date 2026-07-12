#!/usr/bin/env python3
"""
TISA Robust Connection Tester
Prueba múltiples IPs y configura la mejor conexión automáticamente.
"""

import pymongo
import socket
import time
import json
import os
import sys
from datetime import datetime

def test_hostname_resolution(host):
    """Intenta resolver hostname a IP."""
    try:
        ip = socket.gethostbyname(host)
        return ip
    except:
        return None

def test_tcp_connection(host, port, timeout=3):
    """Prueba conexión TCP básica."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
        sock.close()
        return True
    except:
        return False

def test_mongo_connection(host, port, timeout_ms=5000):
    """Prueba conexión MongoDB con timeouts optimizados."""
    try:
        client = pymongo.MongoClient(
            host, port,
            serverSelectionTimeoutMS=timeout_ms,
            connectTimeoutMS=timeout_ms,
            socketTimeoutMS=timeout_ms * 2,
            retryWrites=True,
            maxPoolSize=1,
        )
        info = client.server_info()
        db = client.dry_mill
        collections = db.list_collection_names()
        client.close()
        return True, info.get('version'), len(collections)
    except Exception as e:
        return False, None, str(e)

def test_tisa_stomp(host, port, user="tisa", password="tisa", timeout=5):
    """Prueba conexión STOMP básica."""
    try:
        import stomp
        conn = stomp.Connection([(host, port)], timeout=timeout)
        conn.connect(user, password, wait=True)
        if conn.is_connected():
            conn.disconnect()
            return True
        return False
    except Exception as e:
        return False

def main():
    print("=" * 70)
    print("TISA ROBUST CONNECTION TESTER")
    print("=" * 70)
    
    # IPs a probar (en orden de prioridad)
    ips_to_test = [
        "192.168.22.10",      # Primaria
        "192.168.22.11",      # Alternativa 1
        "192.168.22.9",       # Alternativa 2
        "localhost",          # Local
        "127.0.0.1",          # Local explícito
    ]
    
    # Si hay env var TISA_HOST, probarlo primero
    if os.getenv("TISA_HOST"):
        ips_to_test.insert(0, os.getenv("TISA_HOST"))
    
    results = {}
    
    for ip in ips_to_test:
        print(f"\n[TEST] {ip}:")
        results[ip] = {
            "tcp_mongo": False,
            "tcp_stomp": False,
            "mongo_ok": False,
            "stomp_ok": False,
            "details": {}
        }
        
        # Test TCP Mongo
        print(f"  ├─ TCP:27017 (Mongo)...", end=" ", flush=True)
        tcp_ok = test_tcp_connection(ip, 27017, timeout=3)
        results[ip]["tcp_mongo"] = tcp_ok
        print("✓" if tcp_ok else "✗")
        
        if tcp_ok:
            print(f"  ├─ Mongo handshake...", end=" ", flush=True)
            mongo_ok, version, detail = test_mongo_connection(ip, 27017)
            results[ip]["mongo_ok"] = mongo_ok
            if mongo_ok:
                print(f"✓ (v{version}, {detail} colecciones)")
                results[ip]["details"]["mongo_version"] = version
                results[ip]["details"]["collections"] = detail
            else:
                print(f"✗ ({detail})")
                results[ip]["details"]["mongo_error"] = detail
        
        # Test TCP STOMP
        print(f"  ├─ TCP:61613 (STOMP)...", end=" ", flush=True)
        tcp_ok = test_tcp_connection(ip, 61613, timeout=3)
        results[ip]["tcp_stomp"] = tcp_ok
        print("✓" if tcp_ok else "✗")
        
        if tcp_ok:
            print(f"  └─ STOMP handshake...", end=" ", flush=True)
            stomp_ok = test_tisa_stomp(ip, 61613)
            results[ip]["stomp_ok"] = stomp_ok
            print("✓" if stomp_ok else "✗")
    
    # Resumen y recomendación
    print("\n" + "=" * 70)
    print("RESUMEN:")
    print("=" * 70)
    
    best_ip = None
    best_score = -1
    
    for ip, data in results.items():
        score = sum([data["tcp_mongo"], data["tcp_stomp"], data["mongo_ok"], data["stomp_ok"]])
        status_parts = []
        if data["tcp_mongo"]:
            status_parts.append("TCP:27017✓")
        if data["mongo_ok"]:
            status_parts.append("Mongo✓")
        if data["tcp_stomp"]:
            status_parts.append("TCP:61613✓")
        if data["stomp_ok"]:
            status_parts.append("STOMP✓")
        
        status = " | ".join(status_parts) if status_parts else "SIN CONEXIÓN"
        print(f"{ip:20} [{score}/4] {status}")
        
        if score > best_score:
            best_score = score
            best_ip = ip
    
    print("\n" + "=" * 70)
    if best_score >= 2:
        print(f"✓ RECOMENDACIÓN: Usar {best_ip} (score {best_score}/4)")
        print(f"\nConfigura:")
        print(f"  export TISA_HOST={best_ip}")
        print(f"\nO modifica src/backend/main.py línea 874:")
        print(f"  TISA_HOST = os.getenv(\"TISA_HOST\", \"{best_ip}\")")
    else:
        print("✗ CRÍTICO: No hay conexión estable a TISA en ninguna IP.")
        print("  Opciones:")
        print("  1. Contacta IT para restaurar conectividad")
        print("  2. Usa modo offline: python scripts/simulate_offline_line.py")
        print("  3. Especifica otra IP: export TISA_HOST=x.x.x.x")
    
    print("=" * 70)
    
    # Guardar resultados en JSON
    with open("tisa_test_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("\nResultados guardados en: tisa_test_results.json")

if __name__ == "__main__":
    main()
