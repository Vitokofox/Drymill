import sys
import os
from datetime import datetime

# Add path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__))))

from core.postgres import get_postgres_conn
from psycopg.rows import dict_row

try:
    conn = get_postgres_conn()
    with conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # Resolve active program
            cur.execute(
                """
                SELECT id_programa FROM programas
                WHERE estado = 'ACTIVO'
                LIMIT 1;
                """
            )
            prog_row = cur.fetchone()
            if not prog_row:
                print("No active program found in DB.")
                sys.exit(0)
            id_programa = str(prog_row["id_programa"])
            print(f"Active program ID: {id_programa}")

            cur.execute(
                """
                SELECT id_muestra, fecha_hora, created_at, calidad_muestra, motivo_descarte,
                       contador_lugs_total, contador_lugs_llenos_total, segundos_desde_muestra_anterior,
                       linea_corriendo, linea_detenida, velocidad_instantanea_lpm
                FROM plc_muestras
                WHERE id_programa = %s
                ORDER BY created_at ASC;
                """,
                (id_programa,)
            )
            rows = cur.fetchall()
            print(f"Total samples for active program: {len(rows)}")
            
            # Count status
            statuses = {}
            reasons = {}
            for r in rows:
                q = r["calidad_muestra"]
                statuses[q] = statuses.get(q, 0) + 1
                if r["motivo_descarte"]:
                    m = r["motivo_descarte"]
                    reasons[m] = reasons.get(m, 0) + 1
                    
            print(f"Quality status counts: {statuses}")
            print(f"Discard reasons counts: {reasons}")
            
            print("\n--- FIRST 5 SAMPLES ---")
            for r in rows[:5]:
                print(r)
                
            print("\n--- LAST 10 SAMPLES ---")
            for r in rows[-10:]:
                print(r)
                
except Exception as e:
    import traceback
    traceback.print_exc()
