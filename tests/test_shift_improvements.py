import os
import sys
import unittest
from fastapi.testclient import TestClient

# Add app/backend to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app", "backend")))

# Set environment variables for testing
os.environ["API_KEY"] = "test-secret-key"
os.environ["ALLOW_CLIENT_KEY_ENDPOINT"] = "true"
os.environ["APP_ENV"] = "development"

from main import app
import core.mongo as mongo
from core.sqlite import get_sqlite_conn, init_mes_tables
import repositories.shift_instance_repository as shift_repo

class TestShiftImprovements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls._orig_demo_mode = mongo.DEMO_MODE
        mongo.DEMO_MODE = True

    @classmethod
    def tearDownClass(cls):
        mongo.DEMO_MODE = cls._orig_demo_mode

    def setUp(self):
        self.reset_mes_tables()

    def reset_mes_tables(self):
        with get_sqlite_conn() as conn:
            conn.execute("DELETE FROM production_program_segments")
            conn.execute("DELETE FROM production_programs")
            conn.execute("DELETE FROM shift_events")
            conn.execute("DELETE FROM shift_instances")
            conn.commit()

    def test_migration_idempotent(self):
        # Verify that calling init_mes_tables when columns already exist does not fail
        try:
            init_mes_tables()
            init_mes_tables() # Run a second time
        except Exception as e:
            self.fail(f"init_mes_tables failed on repeated call: {e}")

    def test_start_shift_with_jornada_and_obs(self):
        payload = {
            "nombre": "Turno 1",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Supervisor A",
            "operador": "Operador A",
            "jornada": "2026-06-08",
            "observaciones_inicio": "Comienzo de jornada sin novedad"
        }
        res = self.client.post("/api/turnos/start", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["shift"]["jornada"], "2026-06-08")
        self.assertEqual(data["shift"]["observaciones_inicio"], "Comienzo de jornada sin novedad")
        self.assertIsNone(data["shift"]["observaciones_cierre"])

        # Check DB directly
        instance = shift_repo.get_shift_instance_by_id(data["shift"]["id"])
        self.assertIsNotNone(instance)
        self.assertEqual(instance["jornada"], "2026-06-08")
        self.assertEqual(instance["observaciones_inicio"], "Comienzo de jornada sin novedad")

    def test_update_shift_details(self):
        # Start a shift
        start_payload = {
            "nombre": "Turno 1",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Supervisor A",
            "operador": "Operador A",
            "jornada": "2026-06-08",
            "observaciones_inicio": "Inicio"
        }
        r_start = self.client.post("/api/turnos/start", json=start_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_start.status_code, 200)

        # Update details
        update_payload = {
            "supervisor": "Supervisor B",
            "operador": "Operador B",
            "nombre": "Turno 1 Modificado",
            "jornada": "2026-06-09",
            "observaciones_inicio": "Inicio Modificado",
            "observaciones_cierre": "Cierre Modificado"
        }
        r_update = self.client.post("/api/turnos/update", json=update_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_update.status_code, 200)
        data = r_update.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["shift"]["supervisor"], "Supervisor B")
        self.assertEqual(data["shift"]["operador"], "Operador B")
        self.assertEqual(data["shift"]["jornada"], "2026-06-09")
        self.assertEqual(data["shift"]["observaciones_inicio"], "Inicio Modificado")
        self.assertEqual(data["shift"]["observaciones_cierre"], "Cierre Modificado")

    def test_close_shift_with_obs_cierre(self):
        # Start a shift
        start_payload = {
            "nombre": "Turno 1",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Supervisor A",
            "operador": "Operador A",
            "jornada": "2026-06-08",
            "observaciones_inicio": "Inicio"
        }
        self.client.post("/api/turnos/start", json=start_payload, headers={"X-API-Key": "test-secret-key"})

        # Close shift
        close_payload = {
            "observaciones_cierre": "Se procesaron todas las piezas con éxito"
        }
        r_close = self.client.post("/api/turnos/close", json=close_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_close.status_code, 200)
        data = r_close.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["shift"]["observaciones_cierre"], "Se procesaron todas las piezas con éxito")
        
        # Verify in SQLite indicators history
        hist = self.client.get("/api/turnos/history", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(hist.status_code, 200)
        history_list = hist.json().get("history", [])
        self.assertGreaterEqual(len(history_list), 1)
        
        # Get indicators latest
        sig = data["shift"]["shift_signature"]
        latest_res = self.client.get(f"/api/indicadores/shift-history/latest?shift_signature={sig}", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(latest_res.status_code, 200)
        latest_data = latest_res.json()
        
        # Payload JSON check
        payload_dict = latest_data["payload"]
        self.assertEqual(payload_dict["shift"]["jornada"], "2026-06-08")
        self.assertEqual(payload_dict["shift"]["observaciones_inicio"], "Inicio")
        self.assertEqual(payload_dict["shift"]["observaciones_cierre"], "Se procesaron todas las piezas con éxito")

    def test_double_active_shift_prevention(self):
        payload = {
            "nombre": "Turno A",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup A",
            "operador": "Op A",
        }
        r1 = self.client.post("/api/turnos/start", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r1.status_code, 200)
        r2 = self.client.post("/api/turnos/start", json={**payload, "nombre": "Turno B"}, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r2.status_code, 400)
        self.assertIn("Ya existe un turno activo", r2.json()["error"])

    def test_cross_midnight_shift_jornada_difference(self):
        # Cross midnight shift: started on date calendar X but has a distinct operational jornada
        payload = {
            "nombre": "Turno Noche",
            "inicio": "20:00",
            "termino": "08:00",
            "colacion": "01:00",
            "supervisor": "Sup",
            "operador": "Op",
            "jornada": "2026-06-08"  # Operational date is June 8, although it ends June 9
        }
        res = self.client.post("/api/turnos/start", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["shift"]["jornada"], "2026-06-08")

    def test_turns_unification_and_filtering(self):
        # 1. Start a turn to make it ACTIVE
        start_payload = {
            "nombre": "Turno Activo Test",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup Active",
            "operador": "Op Active",
            "jornada": "2026-06-08"
        }
        r_start = self.client.post("/api/turnos/start", json=start_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_start.status_code, 200)
        
        # 2. Get /api/turns (default limit, should NOT include active turns by default)
        r_turns_default = self.client.get("/api/turns", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_turns_default.status_code, 200)
        default_list = r_turns_default.json()
        active_ids = [t["_id"] for t in default_list if t.get("status") == "ACTIVE"]
        self.assertEqual(len(active_ids), 0)
        
        # 3. Get /api/turns?include_active=true (should include the active turn)
        r_turns_active = self.client.get("/api/turns?include_active=true", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_turns_active.status_code, 200)
        active_list = r_turns_active.json()
        active_items = [t for t in active_list if t.get("status") == "ACTIVE"]
        self.assertGreaterEqual(len(active_items), 1)
        self.assertEqual(active_items[0]["turn"], "Turno Activo Test")
        self.assertTrue(active_items[0]["_id"].startswith("mes_"))
        
    def test_turn_summary_mes_prefixed(self):
        # Non-existent ID should be 404
        r_404 = self.client.get("/api/turns/mes_99999/summary", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_404.status_code, 404)
        
        # Start and close a turn to archive it
        start_payload = {
            "nombre": "Turno Summary Test",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup Sum",
            "operador": "Op Sum",
            "jornada": "2026-06-08"
        }
        r_start = self.client.post("/api/turnos/start", json=start_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_start.status_code, 200)
        instance_id = r_start.json()["shift"]["id"]
        
        r_close = self.client.post("/api/turnos/close", json={"observaciones_cierre": "Cierre Ok"}, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_close.status_code, 200)
        
        # Query summary by prefixed ID
        r_summary = self.client.get(f"/api/turns/mes_{instance_id}/summary", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_summary.status_code, 200)
        data = r_summary.json()
        self.assertEqual(data["turn_info"]["name"], "Turno Summary Test")
        self.assertEqual(data["turn_info"]["supervisor"], "Sup Sum")
        self.assertEqual(data["turn_info"]["operator"], "Op Sum")
        self.assertEqual(data["turn_info"]["observaciones_cierre"], "Cierre Ok")
        self.assertIn("metrics", data)
        self.assertIn("total_pieces", data["metrics"])

    def test_reports_caching_and_bypass(self):
        # Start and close a turn
        start_payload = {
            "nombre": "Turno Cache Test",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup Cache",
            "operador": "Op Cache",
            "jornada": "2026-06-08"
        }
        r_start = self.client.post("/api/turnos/start", json=start_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_start.status_code, 200)
        shift_data = r_start.json()["shift"]
        
        r_close = self.client.post("/api/turnos/close", json={"observaciones_cierre": "Cierre Cache"}, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_close.status_code, 200)
        
        start_time = shift_data["start_time"]
        end_time = r_close.json()["shift"]["end_time"]
        
        # Query report summary using this date window. Should match SQLite shift.
        # Since MongoDB is offline in test environment, the cache status will be missing/partial.
        r_rep = self.client.get(f"/api/reports/summary?start={start_time}&end={end_time}", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_rep.status_code, 200)
        rep_data = r_rep.json()
        
        # Verify source and cache fields
        self.assertEqual(rep_data["source"], "offline_no_db")
        self.assertIn("cache", rep_data)
        self.assertIsNotNone(rep_data["cache"])
        self.assertEqual(rep_data["cache"]["status"], "missing")
        
        # Bypass cache with force_live=true
        r_rep_live = self.client.get(f"/api/reports/summary?start={start_time}&end={end_time}&force_live=true", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(r_rep_live.status_code, 200)
        rep_live_data = r_rep_live.json()
        self.assertEqual(rep_live_data["source"], "offline_no_db")
        self.assertIsNone(rep_live_data["cache"])

if __name__ == "__main__":
    unittest.main()
