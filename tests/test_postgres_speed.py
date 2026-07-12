import os
import sys
import unittest
from datetime import datetime, date, timedelta
from fastapi.testclient import TestClient

# Add app/backend to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app", "backend")))

os.environ["API_KEY"] = "test-secret-key"
os.environ["ALLOW_CLIENT_KEY_ENDPOINT"] = "true"
os.environ["APP_ENV"] = "development"

from main import app
from repositories.postgres_config_repository import (
    create_supervisor, create_operador, create_escuadria, create_producto
)
import services.turno_programa_service as tp_srv
import services.plc_ingest_service as plc_srv
import services.speed_service as speed_srv
import repositories.postgres_speed_repository as pg_speed_repo
import repositories.postgres_turno_repository as pg_turno_repo
import repositories.postgres_programa_repository as pg_prog_repo
import core.postgres as postgres_core

class TestPostgresSpeedPersistence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Asegurar de que la base de datos PostgreSQL está accesible
        conn = postgres_core.get_postgres_conn()
        if conn is None:
            raise unittest.SkipTest("PostgreSQL no está disponible para pruebas locales.")
        conn.close()
        cls.client = TestClient(app)

    def setUp(self):
        # Inicializar datos requeridos en PostgreSQL
        create_supervisor("Sup Speed Test")
        create_operador("Op Speed Test")
        create_escuadria("Esc_Speed_Test", 38.0, 100.0, 120.0)
        create_producto("Prod Speed Test", "USA", "CEPILLADORA")

        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id_supervisor FROM supervisores WHERE nombre = 'Sup Speed Test';")
                self.id_supervisor = str(cur.fetchone()[0])
                cur.execute("SELECT id_operador FROM operadores WHERE nombre = 'Op Speed Test';")
                self.id_operador = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_Speed_Test';")
                self.id_escuadria = str(cur.fetchone()[0])
                cur.execute("SELECT id_producto FROM productos WHERE nombre = 'Prod Speed Test';")
                self.id_producto = str(cur.fetchone()[0])
                
                # Limpiar datos históricos de pruebas anteriores
                cur.execute("DELETE FROM velocidad_programa;")
                cur.execute("DELETE FROM lugs;")
                cur.execute("DELETE FROM plc_muestras;")
                cur.execute("DELETE FROM programas;")
                cur.execute("DELETE FROM turnos;")
        conn.close()

    def test_speed_archiving_and_retrieval_flow(self):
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
        self.assertIsNotNone(id_turno)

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
        self.assertIsNotNone(id_programa)

        # 3. Registrar muestras de PLC para calcular tiempos operacionales
        # Registrar muestra base
        payload_base = {
            "captured_at": "2026-06-12T08:00:00",
            "bmw_total": 1000,
            "bmr_total": 800,
            "source": "test_plc",
            "plc_ip": "192.168.1.100",
            "loader_operational": True,
            "speed_set_lpm": 120.0
        }
        plc_srv.registrar_muestra_plc(payload_base)

        # Registrar muestra con 10 segundos operando (+10 lugs)
        payload_op = {
            "captured_at": "2026-06-12T08:00:10",
            "bmw_total": 1010,
            "bmr_total": 808,
            "source": "test_plc",
            "plc_ip": "192.168.1.100",
            "loader_operational": True,
            "speed_set_lpm": 120.0
        }
        plc_srv.registrar_muestra_plc(payload_op)

        # Registrar muestra con 10 segundos detenido (loader_operational=False, delta_lugs=0)
        payload_stop = {
            "captured_at": "2026-06-12T08:00:20",
            "bmw_total": 1010,
            "bmr_total": 808,
            "source": "test_plc",
            "plc_ip": "192.168.1.100",
            "loader_operational": False,
            "speed_set_lpm": 120.0
        }
        plc_srv.registrar_muestra_plc(payload_stop)

        # 4. Modificar SQLite para asegurar que tenemos una sesión de turno registrada allí
        # de modo que compute_speed_buckets_for_shift no falle en SQLite.
        from core.sqlite import get_sqlite_conn
        with get_sqlite_conn() as conn:
            conn.execute("DELETE FROM shift_instances;")
            conn.execute(
                """
                INSERT INTO shift_instances (id, nombre, inicio, termino, colacion, supervisor, operador, status, start_time, created_at, updated_at)
                VALUES (1, 'T1', '08:00', '20:00', '13:00', 'Sup Speed Test', 'Op Speed Test', 'ACTIVE', '2026-06-12T08:00:00', '2026-06-12T08:00:00', '2026-06-12T08:00:00');
                """
            )
            # También insertar un lug counter snapshot correspondiente en SQLite
            conn.execute("DELETE FROM lug_counter_snapshots;")
            conn.execute(
                """
                INSERT INTO lug_counter_snapshots (captured_at, shift_date, shift_name, source, plc_ip, bmw_total, bmr_total, loader_operational, speed_set_lpm, payload_json)
                VALUES ('2026-06-12T08:00:00', '2026-06-12', 'T1', 'test_plc', '192.168.1.100', 1000, 800, 1, 120.0, '{}');
                """
            )
            conn.execute(
                """
                INSERT INTO lug_counter_snapshots (captured_at, shift_date, shift_name, source, plc_ip, bmw_total, bmr_total, loader_operational, speed_set_lpm, payload_json)
                VALUES ('2026-06-12T08:00:10', '2026-06-12', 'T1', 'test_plc', '192.168.1.100', 1010, 808, 1, 120.0, '{}');
                """
            )
            conn.execute(
                """
                INSERT INTO lug_counter_snapshots (captured_at, shift_date, shift_name, source, plc_ip, bmw_total, bmr_total, loader_operational, speed_set_lpm, payload_json)
                VALUES ('2026-06-12T08:00:20', '2026-06-12', 'T1', 'test_plc', '192.168.1.100', 1010, 808, 0, 120.0, '{}');
                """
            )
            conn.commit()
        conn.close()

        # 5. Archivar serie de velocidad
        # Esto debería ejecutar en paralelo el cálculo e inserción en PostgreSQL
        archive_res = speed_srv.archive_speed_shift_series(bucket_minutes=10, fecha="2026-06-12", shift_id=1)
        self.assertEqual(archive_res["status"], "ok")

        # 6. Consultar la tabla de PostgreSQL directamente para verificar persistencia
        pg_buckets = pg_speed_repo.get_velocidad_turno(id_turno, bucket_minutos=10)
        self.assertTrue(len(pg_buckets) > 0)
        
        # Verificar segundos operando/detenido en el primer bucket (08:00 - 08:10)
        first_bk = pg_buckets[0]
        self.assertEqual(first_bk["id_turno"], id_turno)
        self.assertEqual(first_bk["id_programa"], id_programa)
        self.assertEqual(first_bk["bucket_minutos"], 10)
        # 10 segundos operando + 10 segundos detenido calculados enSetUp
        self.assertEqual(first_bk["segundos_operando"], 10)
        self.assertEqual(first_bk["segundos_detenido"], 10)
        self.assertEqual(first_bk["potencial_lpm"], 120.0)

        # 7. Probar endpoints REST de FastAPI
        headers = {"X-API-Key": "test-secret-key"}
        
        # Consultar la serie de velocidad (debería leer preferentemente de PostgreSQL ahora que hay datos archivados)
        resp = self.client.get("/api/speed/shift-series?bucket_minutes=10&fecha=2026-06-12", headers=headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["lug_counter"]["source"], "postgres_velocidad_programa")
        self.assertTrue(len(data["items"]) > 0)
        
        # Consultar por id_turno
        resp_turno = self.client.get(f"/api/speed/turno/{id_turno}?bucket_minutes=10", headers=headers)
        self.assertEqual(resp_turno.status_code, 200)
        self.assertEqual(resp_turno.json()["status"], "ok")
        self.assertEqual(resp_turno.json()["shift"]["shift_instance_id"], id_turno)
        
        # Consultar por id_programa
        resp_prog = self.client.get(f"/api/speed/program/{id_programa}?bucket_minutes=10", headers=headers)
        self.assertEqual(resp_prog.status_code, 200)
        self.assertEqual(resp_prog.json()["status"], "ok")
        self.assertEqual(resp_prog.json()["program"]["id_programa"], id_programa)

        # Validaciones de errores (bucket_minutes inválido = 400)
        resp_err = self.client.get(f"/api/speed/turno/{id_turno}?bucket_minutes=15", headers=headers)
        self.assertEqual(resp_err.status_code, 400)

        resp_err2 = self.client.get(f"/api/speed/program/{id_programa}?bucket_minutes=15", headers=headers)
        self.assertEqual(resp_err2.status_code, 400)

if __name__ == "__main__":
    unittest.main()
