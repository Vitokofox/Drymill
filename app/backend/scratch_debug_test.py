import os
import sys
from datetime import datetime, date

# Add paths
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__))))

os.environ["API_KEY"] = "test-secret-key"
os.environ["ALLOW_CLIENT_KEY_ENDPOINT"] = "true"
os.environ["APP_ENV"] = "development"

from repositories.postgres_config_repository import (
    create_supervisor, create_operador, create_escuadria, create_producto
)
import services.turno_programa_service as tp_srv
import services.plc_ingest_service as plc_srv
import repositories.postgres_plc_repository as pg_plc_repo
import core.postgres as postgres_core
from psycopg.rows import dict_row

try:
    # Set up config
    create_supervisor("Sup PLC Test")
    create_operador("Op PLC Test")
    create_escuadria("Esc_PLC_Test", 38.0, 100.0, 150.0)
    create_producto("Prod_PLC_Test", "EXPORT", "AMBAS")

    conn = postgres_core.get_postgres_conn()
    with conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id_supervisor FROM supervisores WHERE nombre = 'Sup PLC Test';")
            id_supervisor = str(cur.fetchone()[0])
            cur.execute("SELECT id_operador FROM operadores WHERE nombre = 'Op PLC Test';")
            id_operador = str(cur.fetchone()[0])
            cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_PLC_Test';")
            id_escuadria = str(cur.fetchone()[0])
            cur.execute("SELECT id_producto FROM productos WHERE nombre = 'Prod_PLC_Test';")
            id_producto = str(cur.fetchone()[0])
            
            cur.execute("DELETE FROM lugs;")
            cur.execute("DELETE FROM plc_muestras;")
            cur.execute("DELETE FROM turnos;")

    # 1. Crear turno activo
    t_data = {
        "fecha_turno": date(2026, 6, 12),
        "turno": "T1",
        "jornada": "DIA",
        "id_supervisor": id_supervisor,
        "id_operador": id_operador,
        "hora_inicio": datetime(2026, 6, 12, 8, 0),
        "hora_fin": datetime(2026, 6, 12, 20, 0),
        "estado": "ACTIVO"
    }
    id_turno = tp_srv.crear_turno(t_data)
    print(f"Created shift ID: {id_turno}")

    # 2. Crear programa activo
    p_data = {
        "estado": "ACTIVO",
        "hora_inicio": datetime(2026, 6, 12, 8, 0),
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
    print(f"Created program ID: {id_programa}")

    # 3. Registrar primera muestra
    payload1 = {
        "captured_at": "2026-06-12T08:00:00",
        "bmw_total": 1000,
        "bmr_total": 800,
        "source": "test_plc",
        "plc_ip": "192.168.1.100",
        "loader_operational": True,
        "speed_set_lpm": 130.0
    }
    id_m1 = plc_srv.registrar_muestra_plc(payload1)
    print(f"Registered sample 1 ID: {id_m1}")

    # Print database state after sample 1
    conn = postgres_core.get_postgres_conn()
    with conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id_muestra, calidad_muestra, motivo_descarte FROM plc_muestras WHERE id_muestra = %s;", (id_m1,))
            print("Sample 1 in DB:", cur.fetchone())

    # 4. Registrar segunda muestra
    payload2 = {
        "captured_at": "2026-06-12T08:00:10",
        "bmw_total": 1005,
        "bmr_total": 803,
        "source": "test_plc",
        "plc_ip": "192.168.1.100",
        "loader_operational": True,
        "speed_set_lpm": 130.0
    }
    id_m2 = plc_srv.registrar_muestra_plc(payload2)
    print(f"Registered sample 2 ID: {id_m2}")

    # Print database state after sample 2
    conn = postgres_core.get_postgres_conn()
    with conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id_muestra, calidad_muestra, motivo_descarte FROM plc_muestras WHERE id_muestra = %s;", (id_m2,))
            print("Sample 2 in DB:", cur.fetchone())
            
            cur.execute("SELECT id_muestra, fecha_hora, calidad_muestra, motivo_descarte FROM plc_muestras ORDER BY fecha_hora DESC;")
            print("All samples in DB (ordered by fecha_hora desc):")
            for r in cur.fetchall():
                print(r["id_muestra"], r["fecha_hora"], r["calidad_muestra"], r["motivo_descarte"])

    m2 = pg_plc_repo.get_last_plc_muestra(id_programa)
    print(f"get_last_plc_muestra returned: {m2['id_muestra'] if m2 else None}")

except Exception as e:
    import traceback
    traceback.print_exc()
