import sys
import os
from datetime import datetime, timedelta

# Add path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__))))

from core.postgres import get_postgres_conn
from psycopg.rows import dict_row
import services.turno_programa_service as tp_srv

try:
    active_shift = tp_srv.obtener_turno_activo()
    if active_shift:
        id_turno = active_shift["id_turno"]
        active_prog = tp_srv.obtener_programa_activo(id_turno)
        if active_prog:
            id_programa = active_prog["id_programa"]
            print(f"Active program ID: {id_programa}")
            
            conn = get_postgres_conn()
            with conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """
                        SELECT fecha_hora, segundos_desde_muestra_anterior, delta_piezas,
                               linea_corriendo, linea_detenida, velocidad_instantanea_lpm, calidad_muestra
                        FROM plc_muestras
                        WHERE id_programa = %s
                        ORDER BY fecha_hora ASC;
                        """,
                        (id_programa,)
                    )
                    samples = cur.fetchall()
                    
                    print(f"Total samples found: {len(samples)}")
                    
                    # Analyze samples
                    stopped_sec = 0.0
                    running_sec = 0.0
                    total_sec = 0.0
                    
                    for i, s in enumerate(samples):
                        seg = float(s["segundos_desde_muestra_anterior"] or 0.0)
                        total_sec += seg
                        is_stopped = (
                            s.get("linea_detenida") is True or 
                            s.get("linea_corriendo") is False or 
                            s.get("velocidad_instantanea_lpm") is None or 
                            float(s.get("velocidad_instantanea_lpm") or 0.0) <= 0.0
                        )
                        if is_stopped:
                            stopped_sec += seg
                        else:
                            running_sec += seg
                            
                    print(f"Sum of sample durations: {total_sec:.2f} seconds ({total_sec/60.0:.2f} minutes)")
                    print(f"Stopped time: {stopped_sec:.2f} seconds ({stopped_sec/60.0:.2f} minutes)")
                    print(f"Running time: {running_sec:.2f} seconds ({running_sec/60.0:.2f} minutes)")
                    
                    # Print recent samples that are stopped
                    print("\n--- RECENT STOPPED SAMPLES ---")
                    stopped_samples = [s for s in samples if (
                        s.get("linea_detenida") is True or 
                        s.get("linea_corriendo") is False or 
                        s.get("velocidad_instantanea_lpm") is None or 
                        float(s.get("velocidad_instantanea_lpm") or 0.0) <= 0.0
                    )]
                    for s in stopped_samples[-10:]:
                        print(f"Time: {s['fecha_hora']}, Segundos: {s['segundos_desde_muestra_anterior']}, Corriendo: {s['linea_corriendo']}, Detenida: {s['linea_detenida']}, Velocidad: {s['velocidad_instantanea_lpm']}")
        else:
            print("No active program found.")
    else:
        print("No active shift found.")
except Exception as e:
    import traceback
    traceback.print_exc()
