import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "app" / "backend"
sys.path.insert(0, str(BACKEND))

from core.postgres import check_postgres_connection, init_postgres_base_schema


print("Validando conexión PostgreSQL desde core.postgres...")

info = check_postgres_connection()
print("Conexión OK:")
print(info)

print("Creando tabla mínima de validación...")
init_postgres_base_schema()

print("PostgreSQL integrado correctamente al backend.")
