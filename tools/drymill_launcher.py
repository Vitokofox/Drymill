import os
import sys
import time
import socket
import logging
import subprocess
import webbrowser
import urllib.request
import urllib.error

# Determinar directorio raíz del proyecto
if getattr(sys, 'frozen', False):
    # Si es ejecutable PyInstaller
    PROJECT_ROOT = os.path.dirname(sys.executable)
else:
    # Si es script Python en tools/
    PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Configurar logging
LOGS_DIR = os.path.join(PROJECT_ROOT, "logs")
os.makedirs(LOGS_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOGS_DIR, "drymill_launcher.log")

logger = logging.getLogger("DrymillLauncher")
logger.setLevel(logging.INFO)

fh = logging.FileHandler(LOG_FILE, encoding='utf-8')
fh.setLevel(logging.INFO)
fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

ch = logging.StreamHandler()
ch.setLevel(logging.INFO)
ch.setFormatter(logging.Formatter('%(message)s'))

logger.addHandler(fh)
logger.addHandler(ch)

BACKEND_DIR = os.path.join(PROJECT_ROOT, "app", "backend")

def verify_env():
    env_path = os.path.join(PROJECT_ROOT, ".env")
    if not os.path.exists(env_path):
        logger.error("No se encontró el archivo .env. Por favor, ejecute DrymillSetup.exe primero.")
        return False
    return True

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def check_postgres_service():
    logger.info("Verificando servicio PostgreSQL...")
    try:
        # Get list of services matching 'postgresql'
        result = subprocess.run(['sc', 'query', 'state=', 'all'], capture_output=True, text=True)
        lines = result.stdout.splitlines()
        services = []
        for line in lines:
            if "SERVICE_NAME" in line and "postgresql" in line.lower():
                svc_name = line.split(":", 1)[1].strip()
                services.append(svc_name)
        
        if not services:
            logger.warning("No se detectó ningún servicio de PostgreSQL instalado.")
            return False
            
        services.sort(reverse=True)
        target_service = services[0]
        
        # Check status
        result = subprocess.run(['sc', 'query', target_service], capture_output=True, text=True)
        if "RUNNING" in result.stdout:
            logger.info("PostgreSQL está corriendo.")
            return True
        else:
            logger.info(f"PostgreSQL está detenido. Intentando iniciar {target_service}...")
            start_result = subprocess.run(['net', 'start', target_service], capture_output=True, text=True)
            if start_result.returncode == 0:
                logger.info("PostgreSQL iniciado correctamente.")
                return True
            else:
                logger.error("No se pudo iniciar PostgreSQL. Revise los permisos.")
                return False
    except Exception as e:
        logger.error(f"Error verificando PostgreSQL: {e}")
        return False

def is_port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('127.0.0.1', port)) == 0

def is_drymill_running(port):
    try:
        url = f"http://127.0.0.1:{port}/api/health"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=3) as response:
            if response.status == 200:
                return True
    except Exception:
        pass
    
    try:
        url2 = f"http://127.0.0.1:{port}/v2/"
        req2 = urllib.request.Request(url2, method="GET")
        with urllib.request.urlopen(req2, timeout=3) as response2:
            if response2.status == 200:
                return True
    except Exception:
        pass
        
    return False

def show_access_urls(local_ip):
    print("\n" + "="*50)
    print(" Drymill 2.0 está listo!")
    print("="*50)
    print(f"Acceso en este PC:\n -> http://127.0.0.1:8010/v2/\n")
    if local_ip != "127.0.0.1":
        print(f"Acceso desde otros PCs (Red Local):\n -> http://{local_ip}:8010/v2/\n")
    print("="*50)

def main():
    logger.info("=== Iniciando DrymillLauncher ===")
    
    if not verify_env():
        input("Presione ENTER para salir...")
        sys.exit(1)
        
    check_postgres_service()
    
    port = 8010
    local_ip = get_local_ip()
    
    if is_port_in_use(port):
        logger.info(f"El puerto {port} está ocupado. Verificando si es Drymill...")
        if is_drymill_running(port):
            logger.info("Drymill ya se encuentra en ejecución.")
            show_access_urls(local_ip)
            webbrowser.open(f"http://127.0.0.1:{port}/v2/")
            input("Presione ENTER para salir del Launcher (el servidor continuará corriendo en background)...")
            sys.exit(0)
        else:
            logger.error(f"El puerto {port} está ocupado por otro proceso. Por favor, libere el puerto y vuelva a intentar.")
            input("Presione ENTER para salir...")
            sys.exit(1)
            
    # Intentar ejecutar el monitor PLC si existe
    plc_script = os.path.join(PROJECT_ROOT, "run_plc_monitor.bat")
    if os.path.exists(plc_script):
        logger.info("Iniciando monitor PLC...")
        subprocess.Popen(['cmd', '/c', 'start', plc_script], cwd=PROJECT_ROOT)
    
    # Iniciar backend
    logger.info("Iniciando servidor backend (Uvicorn)...")
    
    # Nos aseguramos de estar en el directorio correcto y agregar al PYTHONPATH
    env = os.environ.copy()
    if "PYTHONPATH" in env:
        env["PYTHONPATH"] = f"{PROJECT_ROOT};{env['PYTHONPATH']}"
    else:
        env["PYTHONPATH"] = PROJECT_ROOT
        
    uvicorn_cmd = [sys.executable, "-m", "uvicorn", "app.backend.main:app", "--host", "0.0.0.0", "--port", str(port)]
    
    # Iniciamos el proceso y lo dejamos corriendo
    process = subprocess.Popen(uvicorn_cmd, cwd=PROJECT_ROOT, env=env)
    
    # Esperar unos segundos para verificar que no falle inmediatamente
    time.sleep(3)
    if process.poll() is not None:
        logger.error("El servidor backend se cerró inesperadamente.")
        input("Presione ENTER para salir...")
        sys.exit(1)
        
    show_access_urls(local_ip)
    
    logger.info("Abriendo interfaz en el navegador...")
    webbrowser.open(f"http://127.0.0.1:{port}/v2/")
    
    try:
        process.wait()
    except KeyboardInterrupt:
        logger.info("Deteniendo servidor...")
        process.terminate()

if __name__ == "__main__":
    main()
