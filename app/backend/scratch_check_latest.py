import sys
import os

# Add paths
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__))))

import services.turno_programa_service as tp_srv
from core.postgres import get_postgres_conn
from psycopg.rows import dict_row

def test_db():
    conn = get_postgres_conn()
    with conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM vw_programas_detalle;")
            rows = cur.fetchall()
            print("vw_programas_detalle rows:")
            for r in rows:
                print({k: v for k, v in r.items() if k in [
                    'id_programa', 'orden_programa', 'minutos_programa_maquina_base',
                    'minutos_operativo_programa', 'minutos_detenido_programa',
                    'lugs_total_programa', 'lugs_llenos_programa', 'potencial_linea_lpm',
                    'velocidad_real_limpia_lpm'
                ]})
            
            # Print global KPIs calculation outcome
            kpis = tp_srv.obtener_programas_con_kpis(str(rows[0]['id_turno'])) if rows else []
            print("KPIs:", kpis)
            global_kpis = tp_srv.calcular_kpis_globales_ponderados(kpis)
            print("Global KPIs calculated:", global_kpis)

if __name__ == "__main__":
    test_db()
