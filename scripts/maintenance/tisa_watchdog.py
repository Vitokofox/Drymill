#!/usr/bin/env python3
"""
TISA Watchdog Monitor
Monitorea conexión a TISA y reinicia backend cuando se recupera.
"""

import socket
import time
import subprocess
import sys
import json
import os
from datetime import datetime

class TISAWatchdog:
    def __init__(self, host="192.168.22.10", mongo_port=27017, stomp_port=61613):
        self.host = os.getenv("TISA_HOST", host)
        self.mongo_port = mongo_port
        self.stomp_port = stomp_port
        self.was_connected = False
        self.consecutive_failures = 0
        self.consecutive_success = 0
        self.max_failures_before_alert = 3
        self.max_success_before_recovery = 3
        self.status_file = "tisa_watchdog_status.json"
        
    def test_port(self, port, timeout=3):
        """Prueba si un puerto está disponible."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            result = sock.connect_ex((self.host, port))
            sock.close()
            return result == 0
        except:
            return False
    
    def is_tisa_available(self):
        """Comprueba si TISA está disponible (ambos puertos)."""
        mongo_ok = self.test_port(self.mongo_port)
        stomp_ok = self.test_port(self.stomp_port)
        return mongo_ok and stomp_ok
    
    def restart_backend(self):
        """Reinicia el backend."""
        try:
            print(f"\n[WATCHDOG] 🔄 Reiniciando backend...")
            # Intenta matar proceso anterior
            os.system("taskkill /F /IM python.exe /T 2>NUL")
            time.sleep(2)
            
            # Inicia backend nuevo
            venv_python = r"e:\Drymill_2.0\.venv\Scripts\python.exe"
            backend_path = r"e:\Drymill_2.0\app\backend\main.py"
            
            if os.path.exists(venv_python) and os.path.exists(backend_path):
                subprocess.Popen([venv_python, backend_path])
                print(f"[WATCHDOG] ✓ Backend iniciado")
                time.sleep(5)
                return True
            else:
                print(f"[WATCHDOG] ✗ No encontrado: {venv_python} o {backend_path}")
                return False
        except Exception as e:
            print(f"[WATCHDOG] ✗ Error al reiniciar: {e}")
            return False
    
    def save_status(self, status, message=""):
        """Guarda estado en archivo JSON."""
        data = {
            "timestamp": datetime.now().isoformat(),
            "host": self.host,
            "status": status,
            "mongo_port": self.mongo_port,
            "stomp_port": self.stomp_port,
            "message": message,
            "consecutive_failures": self.consecutive_failures,
            "consecutive_success": self.consecutive_success
        }
        try:
            with open(self.status_file, "w") as f:
                json.dump(data, f, indent=2)
        except:
            pass
    
    def run(self, check_interval=10):
        """
        Corre el watchdog indefinidamente.
        check_interval: segundos entre chequeos
        """
        print("=" * 70)
        print(f"TISA WATCHDOG MONITOR")
        print(f"Host: {self.host}")
        print(f"Puertos: {self.mongo_port} (Mongo), {self.stomp_port} (STOMP)")
        print(f"Intervalo de chequeo: {check_interval}s")
        print("=" * 70)
        
        try:
            while True:
                now = datetime.now().strftime("%H:%M:%S")
                is_connected = self.is_tisa_available()
                
                if is_connected:
                    self.consecutive_failures = 0
                    self.consecutive_success += 1
                    
                    if self.consecutive_success == 1:
                        print(f"\n[{now}] ⚠️  Conexión recuperada (1/{self.max_success_before_recovery})")
                        self.save_status("RECOVERING", "Primera conexión exitosa")
                    elif self.consecutive_success < self.max_success_before_recovery:
                        print(f"[{now}] 🟢 Conexión estable ({self.consecutive_success}/{self.max_success_before_recovery})")
                    elif self.consecutive_success == self.max_success_before_recovery:
                        print(f"[{now}] ✓ TISA RESTORED - Reiniciando backend...")
                        self.save_status("RESTORING", "Iniciando reinicio de backend")
                        
                        if self.restart_backend():
                            print(f"[{now}] ✅ Backend reiniciado exitosamente")
                            self.was_connected = True
                            self.consecutive_success = 0
                            self.save_status("ONLINE", "Backend activo")
                        else:
                            print(f"[{now}] ❌ Falla al reiniciar backend")
                            self.save_status("ERROR", "Falla al reiniciar backend")
                    else:
                        # Sigue en línea
                        if self.consecutive_success % 6 == 0:  # Log cada minuto
                            print(f"[{now}] 🟢 TISA en línea")
                
                else:
                    self.consecutive_success = 0
                    self.consecutive_failures += 1
                    
                    if self.consecutive_failures == 1:
                        print(f"\n[{now}] ⚠️  Conexión perdida (1/{self.max_failures_before_alert})")
                        self.save_status("FAILING", "Primera desconexión detectada")
                        self.was_connected = False
                    elif self.consecutive_failures < self.max_failures_before_alert:
                        print(f"[{now}] 🔴 Sin conexión ({self.consecutive_failures}/{self.max_failures_before_alert})")
                    elif self.consecutive_failures == self.max_failures_before_alert:
                        print(f"[{now}] ❌ TISA OFFLINE - Backend en modo degradado")
                        self.save_status("OFFLINE", "TISA no disponible")
                    else:
                        # Sigue offline
                        if self.consecutive_failures % 12 == 0:  # Log cada 2 minutos
                            print(f"[{now}] 🔴 TISA offline (intentos: {self.consecutive_failures})")
                
                time.sleep(check_interval)
        
        except KeyboardInterrupt:
            print("\n\n[WATCHDOG] Detenido por usuario")
            self.save_status("STOPPED", "Detenido por usuario")

if __name__ == "__main__":
    watchdog = TISAWatchdog()
    watchdog.run(check_interval=10)  # Chequea cada 10 segundos
