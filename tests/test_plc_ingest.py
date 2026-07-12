import os
import sys
import unittest
from datetime import datetime, date, timedelta

# Add app/backend to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app", "backend")))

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

class TestPlcIngestService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Asegurar de que la base de datos PostgreSQL está accesible
        conn = postgres_core.get_postgres_conn()
        if conn is None:
            raise unittest.SkipTest("PostgreSQL no está disponible para pruebas locales.")
        conn.close()

    def setUp(self):
        # Inicializar datos requeridos
        create_supervisor("Sup PLC Test")
        create_operador("Op PLC Test")
        create_escuadria("Esc_PLC_Test", 38.0, 100.0, 150.0)
        create_producto("Prod_PLC_Test", "EXPORT", "AMBAS")

        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id_supervisor FROM supervisores WHERE nombre = 'Sup PLC Test';")
                self.id_supervisor = str(cur.fetchone()[0])
                cur.execute("SELECT id_operador FROM operadores WHERE nombre = 'Op PLC Test';")
                self.id_operador = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_PLC_Test';")
                self.id_escuadria = str(cur.fetchone()[0])
                cur.execute("SELECT id_producto FROM productos WHERE nombre = 'Prod_PLC_Test';")
                self.id_producto = str(cur.fetchone()[0])
                
                # Limpiar datos anteriores
                cur.execute("DELETE FROM lugs;")
                cur.execute("DELETE FROM plc_muestras;")
                cur.execute("DELETE FROM turnos;")
        conn.close()

    def test_calcular_deltas_contra_muestra_anterior(self):
        # 1. Caso base sin muestra anterior
        payload = {
            "captured_at": "2026-06-12T08:00:00",
            "bmw_total": 100,
            "bmr_total": 80,
            "source": "test_src",
            "plc_ip": "127.0.0.1"
        }
        res_base = plc_srv.calcular_deltas_contra_muestra_anterior(payload, None)
        self.assertEqual(res_base["delta_lugs_total"], 0)
        self.assertEqual(res_base["delta_lugs_llenos"], 0)
        self.assertEqual(res_base["delta_lugs_vacios"], 0)
        self.assertEqual(res_base["delta_piezas"], 0)
        self.assertEqual(res_base["segundos_desde_muestra_anterior"], 0.0)
        self.assertFalse(res_base["is_reset"])

        # 2. Caso estándar con incremento
        ultima = {
            "contador_lugs_total": 100,
            "contador_lugs_llenos_total": 80,
            "contador_lugs_vacios_total": 20,
            "contador_piezas_total": 80,
            "fecha_hora": "2026-06-12T08:00:00"
        }
        payload2 = {
            "captured_at": "2026-06-12T08:00:10",
            "bmw_total": 110,
            "bmr_total": 88,
            "source": "test_src",
            "plc_ip": "127.0.0.1"
        }
        res_normal = plc_srv.calcular_deltas_contra_muestra_anterior(payload2, ultima)
        self.assertEqual(res_normal["delta_lugs_total"], 10)
        self.assertEqual(res_normal["delta_lugs_llenos"], 8)
        self.assertEqual(res_normal["delta_lugs_vacios"], 2)
        self.assertEqual(res_normal["delta_piezas"], 8)
        self.assertEqual(res_normal["segundos_desde_muestra_anterior"], 10.0)
        self.assertFalse(res_normal["is_reset"])

        # 3. Caso con reset de contadores (delta negativo)
        payload_reset = {
            "captured_at": "2026-06-12T08:00:20",
            "bmw_total": 50, # menor a 110
            "bmr_total": 40,
            "source": "test_src",
            "plc_ip": "127.0.0.1"
        }
        res_reset = plc_srv.calcular_deltas_contra_muestra_anterior(payload_reset, {
            "contador_lugs_total": 110,
            "contador_lugs_llenos_total": 88,
            "contador_lugs_vacios_total": 22,
            "contador_piezas_total": 88,
            "fecha_hora": "2026-06-12T08:00:10"
        })
        self.assertEqual(res_reset["delta_lugs_total"], 0)
        self.assertEqual(res_reset["delta_lugs_llenos"], 0)
        self.assertEqual(res_reset["delta_lugs_vacios"], 0)
        self.assertEqual(res_reset["delta_piezas"], 0)
        self.assertTrue(res_reset["is_reset"])

    def test_plc_ingest_flow_with_shift_and_program(self):
        # 1. Crear turno activo
        t_data = {
            "fecha_turno": date(2026, 6, 12),
            "turno": "T1",
            "jornada": "DIA",
            "id_supervisor": self.id_supervisor,
            "id_operador": self.id_operador,
            "hora_inicio": datetime(2026, 6, 12, 8, 0),
            "hora_fin": datetime(2026, 6, 12, 20, 0),
            "estado": "ACTIVO"
        }
        id_turno = tp_srv.crear_turno(t_data)

        # 2. Crear programa activo
        p_data = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 8, 0),
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": self.id_escuadria,
                    "producto_id": self.id_producto
                }
            ]
        }
        id_programa = tp_srv.crear_programa(id_turno, p_data)

        # 3. Registrar primera muestra (Línea base)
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
        self.assertIsNotNone(id_m1)

        # Verificar en base de datos
        m1 = pg_plc_repo.get_last_plc_muestra(id_programa)
        self.assertIsNotNone(m1)
        self.assertEqual(m1["id_muestra"], id_m1)
        self.assertEqual(m1["id_turno"], id_turno)
        self.assertEqual(m1["id_programa"], id_programa)
        self.assertEqual(m1["calidad_muestra"], "VALIDA")
        self.assertEqual(m1["delta_lugs_total"], 0)
        self.assertEqual(m1["contador_lugs_total"], 1000)

        # Validar que no se crearon lugs individuales (porque last_bmw_total = 0)
        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM lugs WHERE id_muestra = %s;", (id_m1,))
                lugs_count = cur.fetchone()[0]
                self.assertEqual(lugs_count, 0)
        conn.close()

        # 4. Registrar segunda muestra (Incremento estándar)
        payload2 = {
            "captured_at": "2026-06-12T08:00:10",
            "bmw_total": 1005, # +5 lugs
            "bmr_total": 803,  # +3 ocupados
            "source": "test_plc",
            "plc_ip": "192.168.1.100",
            "loader_operational": True,
            "speed_set_lpm": 130.0
        }
        id_m2 = plc_srv.registrar_muestra_plc(payload2)
        self.assertIsNotNone(id_m2)

        m2 = pg_plc_repo.get_last_plc_muestra(id_programa)
        self.assertEqual(m2["id_muestra"], id_m2)
        self.assertEqual(m2["delta_lugs_total"], 5)
        self.assertEqual(m2["delta_lugs_llenos"], 3)
        self.assertEqual(m2["delta_lugs_vacios"], 2)
        self.assertEqual(m2["segundos_desde_muestra_anterior"], 10.0)

        # Validar que se crearon lugs individuales (lugs 1001, 1002, 1003, 1004, 1005)
        # 3 ocupados y 2 vacíos
        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT numero_lug, ocupado FROM lugs WHERE id_muestra = %s ORDER BY numero_lug ASC;", (id_m2,))
                lugs = cur.fetchall()
                self.assertEqual(len(lugs), 5)
                # Lugs generados
                self.assertEqual(lugs[0][0], 1001)
                self.assertEqual(lugs[4][0], 1005)
                # Cantidad de ocupados
                ocupados = sum(1 for l in lugs if l[1] is True)
                self.assertEqual(ocupados, 3)
        conn.close()

        # 5. Registrar tercera muestra (Reinicio de contadores)
        payload_reset = {
            "captured_at": "2026-06-12T08:00:20",
            "bmw_total": 200, # reinicio
            "bmr_total": 150,
            "source": "test_plc",
            "plc_ip": "192.168.1.100",
            "loader_operational": True,
            "speed_set_lpm": 130.0
        }
        id_m3 = plc_srv.registrar_muestra_plc(payload_reset)
        self.assertIsNotNone(id_m3)
        
        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT calidad_muestra, motivo_descarte, delta_lugs_total FROM plc_muestras WHERE id_muestra = %s;", (id_m3,))
                m3_db = cur.fetchone()
                self.assertEqual(m3_db[0], "SOSPECHOSA")
                self.assertEqual(m3_db[1], "Reinicio de contadores del PLC")
                self.assertEqual(m3_db[2], 0)
        conn.close()

    def test_plc_ingest_without_active_program(self):
        # Registrar muestra sin turno ni programa
        payload = {
            "captured_at": "2026-06-12T08:00:00",
            "bmw_total": 1000,
            "bmr_total": 800,
            "source": "test_plc",
            "plc_ip": "192.168.1.100"
        }
        id_m = plc_srv.registrar_muestra_plc(payload)
        self.assertIsNotNone(id_m)

        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id_programa, calidad_muestra, motivo_descarte FROM plc_muestras WHERE id_muestra = %s;", (id_m,))
                row = cur.fetchone()
                self.assertIsNone(row[0])
                self.assertEqual(row[1], "SOSPECHOSA")
                self.assertEqual(row[2], "Sin programa activo al momento de la muestra")
        conn.close()

if __name__ == "__main__":
    unittest.main()
