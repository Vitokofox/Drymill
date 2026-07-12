import os
import sys
import glob
import subprocess
import getpass
import secrets
import string
import logging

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
LOG_FILE = os.path.join(LOGS_DIR, "drymill_setup.log")

logger = logging.getLogger("DrymillSetup")
logger.setLevel(logging.INFO)

# File handler
fh = logging.FileHandler(LOG_FILE, encoding='utf-8')
fh.setLevel(logging.INFO)
fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

# Console handler
ch = logging.StreamHandler()
ch.setLevel(logging.INFO)
ch.setFormatter(logging.Formatter('%(message)s'))

logger.addHandler(fh)
logger.addHandler(ch)

def generate_secure_password(length=16):
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for i in range(length))

def find_psql():
    logger.info("Buscando psql.exe en rutas típicas...")
    common_paths = [
        r"C:\Program Files\PostgreSQL\*\bin\psql.exe",
        r"C:\Program Files (x86)\PostgreSQL\*\bin\psql.exe"
    ]
    
    for pattern in common_paths:
        matches = glob.glob(pattern)
        if matches:
            # Ordenar para tomar la versión más reciente (ej. 16 > 15)
            matches.sort(reverse=True)
            logger.info(f"psql.exe encontrado en: {matches[0]}")
            return matches[0]
            
    logger.warning("No se encontró psql.exe automáticamente.")
    return None

def check_postgres_service():
    logger.info("Buscando servicios de PostgreSQL...")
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
        logger.info(f"Servicio detectado: {target_service}")
        
        # Check status
        result = subprocess.run(['sc', 'query', target_service], capture_output=True, text=True)
        if "RUNNING" in result.stdout:
            logger.info(f"El servicio {target_service} está ejecutándose.")
            return True
        else:
            logger.info(f"El servicio {target_service} está detenido. Intentando iniciar...")
            start_result = subprocess.run(['net', 'start', target_service], capture_output=True, text=True)
            if start_result.returncode == 0:
                logger.info(f"Servicio {target_service} iniciado correctamente.")
                return True
            else:
                logger.error(f"No se pudo iniciar el servicio {target_service}. Ejecute DrymillSetup como Administrador.")
                return False
    except Exception as e:
        logger.error(f"Error al verificar servicio: {e}")
        return False

def configure_database(psql_path, pg_password):
    db_name = "drymill_db"
    db_user = "drymill_user"
    app_password = generate_secure_password()
    
    env = os.environ.copy()
    env["PGPASSWORD"] = pg_password
    
    logger.info(f"Configurando usuario '{db_user}' y base de datos '{db_name}'...")
    
    # 1. Check if user exists, create if not
    cmd_check_user = [psql_path, "-U", "postgres", "-c", f"SELECT 1 FROM pg_roles WHERE rolname='{db_user}';"]
    res = subprocess.run(cmd_check_user, env=env, capture_output=True, text=True)
    if "(1 row)" not in res.stdout:
        logger.info(f"Creando usuario {db_user}...")
        cmd_create_user = [psql_path, "-U", "postgres", "-c", f"CREATE USER {db_user} WITH PASSWORD '{app_password}';"]
        subprocess.run(cmd_create_user, env=env, capture_output=True)
    else:
        logger.info(f"El usuario {db_user} ya existe. Actualizando contraseña por seguridad...")
        cmd_update_user = [psql_path, "-U", "postgres", "-c", f"ALTER USER {db_user} WITH PASSWORD '{app_password}';"]
        subprocess.run(cmd_update_user, env=env, capture_output=True)

    # 2. Check if db exists, create if not
    cmd_check_db = [psql_path, "-U", "postgres", "-c", f"SELECT 1 FROM pg_database WHERE datname='{db_name}';"]
    res = subprocess.run(cmd_check_db, env=env, capture_output=True, text=True)
    if "(1 row)" not in res.stdout:
        logger.info(f"Creando base de datos {db_name}...")
        cmd_create_db = [psql_path, "-U", "postgres", "-c", f"CREATE DATABASE {db_name} OWNER {db_user};"]
        subprocess.run(cmd_create_db, env=env, capture_output=True)
    else:
        logger.info(f"La base de datos {db_name} ya existe. Asegurando propietario...")
        cmd_alter_db = [psql_path, "-U", "postgres", "-c", f"ALTER DATABASE {db_name} OWNER TO {db_user};"]
        subprocess.run(cmd_alter_db, env=env, capture_output=True)
        
    return app_password

def run_migrations(psql_path, app_password):
    script_path = os.path.join(PROJECT_ROOT, "create_drymill_v2_tables.sql")
    if not os.path.exists(script_path):
        logger.error(f"No se encontró el script de migración en: {script_path}")
        return False
        
    logger.info("Ejecutando migraciones SQL (idempotentes)...")
    env = os.environ.copy()
    env["PGPASSWORD"] = app_password
    
    cmd_migrate = [psql_path, "-U", "drymill_user", "-d", "drymill_db", "-f", script_path]
    res = subprocess.run(cmd_migrate, env=env, capture_output=True, text=True)
    
    if res.returncode != 0:
        logger.warning(f"Advertencia durante migración (pueden ser notices de tablas existentes): {res.stderr}")
    
    # Ensure privileges on public schema
    cmd_privs = [psql_path, "-U", "postgres", "-d", "drymill_db", "-c", "GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO drymill_user; GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO drymill_user;"]
    env_pg = os.environ.copy()
    subprocess.run(cmd_privs, env=env_pg, capture_output=True)
    
    logger.info("Migraciones finalizadas.")
    return True

def create_env_file(app_password):
    env_path = os.path.join(PROJECT_ROOT, ".env")
    logger.info("Creando/Actualizando archivo .env...")
    
    env_content = f"""POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=drymill_db
POSTGRES_USER=drymill_user
POSTGRES_PASSWORD={app_password}
API_HOST=0.0.0.0
API_PORT=8010
FRONTEND_URL=/v2/
"""
    with open(env_path, "w", encoding="utf-8") as f:
        f.write(env_content)
    logger.info(f"Archivo .env generado correctamente en {env_path}")

def configure_firewall():
    rule_name = "Drymill 2.0 Backend Port 8010"
    logger.info(f"Intentando crear regla de Firewall '{rule_name}'...")
    cmd = ['netsh', 'advfirewall', 'firewall', 'add', 'rule', f'name={rule_name}', 'dir=in', 'action=allow', 'protocol=TCP', 'localport=8010']
    res = subprocess.run(cmd, capture_output=True, text=True)
    
    if res.returncode == 0:
        logger.info("Regla de firewall creada correctamente.")
    else:
        logger.warning("No se pudo crear la regla de firewall automáticamente. ¿Ejecutó como Administrador?")
        logger.warning("Ejecute DrymillSetup.exe como administrador o habilite manualmente el puerto TCP 8010 en Firewall de Windows.")

def main():
    print("="*60)
    print(" Drymill 2.0 - Asistente de Configuración (Setup)")
    print("="*60)
    
    check_postgres_service()
    
    psql_path = find_psql()
    if not psql_path:
        psql_path = input("Ingrese la ruta completa a psql.exe: ").strip()
        if not os.path.exists(psql_path):
            logger.error("Ruta inválida. Saliendo del setup.")
            sys.exit(1)
            
    pg_password = getpass.getpass("Ingrese la contraseña del usuario administrador 'postgres': ")
    
    app_password = configure_database(psql_path, pg_password)
    run_migrations(psql_path, app_password)
    create_env_file(app_password)
    configure_firewall()
    
    # Test connection
    logger.info("Probando conexión final con el usuario de aplicación...")
    env_app = os.environ.copy()
    env_app["PGPASSWORD"] = app_password
    test_cmd = [psql_path, "-U", "drymill_user", "-d", "drymill_db", "-c", "SELECT 1;"]
    test_res = subprocess.run(test_cmd, env=env_app, capture_output=True, text=True)
    
    if test_res.returncode == 0:
        logger.info("Configuración PostgreSQL completada correctamente.")
    else:
        logger.error("Error al probar la conexión con drymill_user. Revise los logs.")
        
    print("\nEl proceso de configuración ha terminado. Puede revisar logs/drymill_setup.log para más detalles.")
    input("Presione ENTER para salir...")

if __name__ == "__main__":
    main()
