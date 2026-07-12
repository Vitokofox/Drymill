import sys
import os
from datetime import datetime, date, timedelta

# Add path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__))))

from core.postgres import get_postgres_conn
from psycopg.rows import dict_row
import services.turno_programa_service as tp_srv

try:
    conn = get_postgres_conn()
    with conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # Get config items
            cur.execute("SELECT id_supervisor FROM supervisores LIMIT 1;")
            sup = cur.fetchone()
            id_supervisor = str(sup["id_supervisor"]) if sup else None
            
            cur.execute("SELECT id_operador FROM operadores LIMIT 1;")
            ope = cur.fetchone()
            id_operador = str(ope["id_operador"]) if ope else None
            
            cur.execute("SELECT id_escuadria FROM escuadrias LIMIT 1;")
            esc = cur.fetchone()
            id_escuadria = str(esc["id_escuadria"]) if esc else None
            
            cur.execute("SELECT id_producto FROM productos LIMIT 1;")
            prod = cur.fetchone()
            id_producto = str(prod["id_producto"]) if prod else None

    if not all([id_supervisor, id_operador, id_escuadria, id_producto]):
        print("Error: Missing config records (supervisores, operadores, escuadrias, or productos).")
        sys.exit(1)

    print(f"Using: Supervisor={id_supervisor}, Operator={id_operador}, Escuadria={id_escuadria}, Product={id_producto}")

    # Times
    now = datetime.now()
    start_shift = now - timedelta(hours=4)
    end_shift = now + timedelta(hours=8)
    
    # 1. Create shift
    t_data = {
        "fecha_turno": start_shift.date(),
        "turno": "T1",
        "jornada": "DIA",
        "id_supervisor": id_supervisor,
        "id_operador": id_operador,
        "hora_inicio": start_shift,
        "hora_fin": end_shift,
        "estado": "ACTIVO"
    }
    id_turno = tp_srv.crear_turno(t_data)
    print(f"Recreated shift ID: {id_turno}")

    # 2. Create program
    start_prog = now - timedelta(hours=3)
    p_data = {
        "estado": "ACTIVO",
        "hora_inicio": start_prog,
        "maquinas": [
            {
                "maquina": "CEPILLADORA",
                "escuadria_id": id_escuadria,
                "producto_id": id_producto
            },
            {
                "maquina": "SORTER",
                "escuadria_id": id_escuadria,
                "producto_id": id_producto
            }
        ]
    }
    id_programa = tp_srv.crear_programa(id_turno, p_data)
    print(f"Recreated program ID: {id_programa}")

except Exception as e:
    import traceback
    traceback.print_exc()
