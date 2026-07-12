import sys
import os

# Add path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__))))

from core.postgres import get_postgres_conn
from psycopg.rows import dict_row

try:
    conn = get_postgres_conn()
    with conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM supervisores;")
            print("SUPERVISORES:", cur.fetchall())
            cur.execute("SELECT * FROM operadores;")
            print("OPERADORES:", cur.fetchall())
            cur.execute("SELECT * FROM escuadrias;")
            print("ESCUADRIAS:", cur.fetchall())
            cur.execute("SELECT * FROM productos;")
            print("PRODUCTOS:", cur.fetchall())
except Exception as e:
    import traceback
    traceback.print_exc()
