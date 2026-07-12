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

# Import app
from main import app
import core.mongo as mongo
import core.sqlite as sqlite
import core.stomp as stomp
from core.sqlite import get_sqlite_conn

class TestDryMillEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        # Mock database states to ensure test predictability
        mongo.DEMO_MODE = True  # offline simulation mode

    def setUp(self):
        self.reset_mes_tables()

    def reset_mes_tables(self):
        with get_sqlite_conn() as conn:
            conn.execute("DELETE FROM production_program_segments")
            conn.execute("DELETE FROM production_programs")
            conn.execute("DELETE FROM shift_events")
            conn.execute("DELETE FROM shift_instances")
            conn.commit()

    def test_health_endpoint(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "online")
        self.assertIn("checks", data)
        self.assertIn("mongodb", data["checks"])
        self.assertIn("sqlite", data["checks"])
        self.assertIn("stomp", data["checks"])

    def test_client_api_key_endpoint_allowed(self):
        # ALLOW_CLIENT_KEY_ENDPOINT is True, should return API key
        response = self.client.get("/api/config/client-api-key")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["api_key"], "test-secret-key")

    def test_client_api_key_endpoint_forbidden(self):
        # Temporarily disable allowance
        from core import config
        original_allow = config.ALLOW_CLIENT_KEY_ENDPOINT
        config.ALLOW_CLIENT_KEY_ENDPOINT = False
        try:
            response = self.client.get("/api/config/client-api-key")
            self.assertEqual(response.status_code, 403)
            self.assertIn("disabled in production", response.json()["detail"])
        finally:
            config.ALLOW_CLIENT_KEY_ENDPOINT = original_allow

    def test_api_security_missing_key(self):
        # Endpoint requiring API Key should fail with 403 if missing header
        response = self.client.get("/api/config/shift")
        self.assertEqual(response.status_code, 403)

    def test_api_security_invalid_key(self):
        response = self.client.get("/api/config/shift", headers={"X-API-Key": "wrong-key"})
        self.assertEqual(response.status_code, 403)

    def test_api_security_valid_key(self):
        # Valid key should pass (might return 200 or whatever configuration data exists)
        response = self.client.get("/api/config/shift", headers={"X-API-Key": "test-secret-key"})
        # Should be 200 or 404/500, but NOT 403 forbidden
        self.assertNotEqual(response.status_code, 403)

    def test_speed_buckets_calculation(self):
        # Test calculation of speed series via service layer logic
        from services.speed_service import compute_speed_buckets_for_shift
        # Compute speed buckets for today (which runs in mock/demo mode without MongoDB)
        result = compute_speed_buckets_for_shift(10)
        self.assertIn("shift", result)
        self.assertIn("items", result)
        self.assertIn("degraded_mode", result)

    def test_shift_config_validation_success(self):
        payload = {
            "nombre": "Turno Test OK",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Supervisor Test",
            "operador": "Operador Test",
            "line_fill_green_percent": 95,
            "line_fill_amber_percent": 80
        }
        response = self.client.post("/api/config/shift", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_shift_config_validation_missing_fields(self):
        payload = {
            "nombre": "Turno Test Fail",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "",
            "operador": "Operador Test"
        }
        response = self.client.post("/api/config/shift", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("supervisor es obligatorio", response.json()["error"])

    def test_shift_config_validation_colacion_outside(self):
        payload = {
            "nombre": "Turno Test Colacion Outside",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "21:00",
            "supervisor": "Supervisor Test",
            "operador": "Operador Test"
        }
        response = self.client.post("/api/config/shift", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("rango de inicio y término", response.json()["error"])

    def test_program_config_validation_success(self):
        # Setup shift first to be 08:00-20:00
        self.client.post("/api/config/shift", json={
            "nombre": "Turno Program",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Supervisor",
            "operador": "Operador"
        }, headers={"X-API-Key": "test-secret-key"})

        payload = {
            "program": {
                "version": 1,
                "items": [
                    {
                        "nombre": "Tramo 1",
                        "inicio": "09:00",
                        "termino": "12:00",
                        "escuadria_cepilladora": "45x120",
                        "escuadria_sorter": "28x90",
                        "activo": True
                    }
                ]
            }
        }
        response = self.client.post("/api/config/consumo-programa", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        # Ensure metadata got associated
        prog = response.json()["program"]
        self.assertEqual(prog["shift_name"], "Turno Program")
        self.assertIsNotNone(prog["shift_signature"])

    def test_program_config_validation_outside_shift(self):
        payload = {
            "program": {
                "version": 1,
                "items": [
                    {
                        "nombre": "Tramo Outside",
                        "inicio": "21:00",
                        "termino": "23:00",
                        "escuadria_cepilladora": "45x120",
                        "escuadria_sorter": "28x90",
                        "activo": True
                    }
                ]
            }
        }
        response = self.client.post("/api/config/consumo-programa", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("está fuera del horario del turno", response.json()["error"])

    def test_program_config_validation_overlap(self):
        payload = {
            "program": {
                "version": 1,
                "items": [
                    {
                        "nombre": "Tramo A",
                        "inicio": "09:00",
                        "termino": "12:00",
                        "escuadria_cepilladora": "45x120",
                        "escuadria_sorter": "28x90",
                        "activo": True
                    },
                    {
                        "nombre": "Tramo B",
                        "inicio": "11:00",
                        "termino": "13:00",
                        "escuadria_cepilladora": "45x120",
                        "escuadria_sorter": "28x90",
                        "activo": True
                    }
                ]
            }
        }
        response = self.client.post("/api/config/consumo-programa", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Traslape de tramos", response.json()["error"])

    def test_mes_start_shift_success(self):
        payload = {
            "nombre": "Turno MES",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup MES",
            "operador": "Op MES",
            "line_fill_green_percent": 95,
            "line_fill_amber_percent": 80,
        }
        response = self.client.post("/api/turnos/start", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["shift"]["status"], "ACTIVE")

    def test_mes_prevent_double_active_shift(self):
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

    def test_mes_program_requires_active_shift(self):
        payload = {
            "items": [
                {
                    "nombre": "Tramo 1",
                    "inicio": "09:00",
                    "termino": "10:00",
                    "escuadria_cepilladora": "45x120",
                    "escuadria_sorter": "28x90",
                    "activo": True,
                }
            ]
        }
        response = self.client.post("/api/program/save", json=payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("sin turno ACTIVE", response.json()["error"])

    def test_mes_save_program_associated_to_active_shift(self):
        start = self.client.post("/api/turnos/start", json={
            "nombre": "Turno Program MES",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup",
            "operador": "Op",
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(start.status_code, 200)

        response = self.client.post("/api/program/save", json={
            "items": [
                {
                    "nombre": "Tramo MES",
                    "inicio": "09:00",
                    "termino": "11:00",
                    "escuadria_cepilladora": "45x120",
                    "escuadria_sorter": "28x90",
                    "activo": True,
                }
            ]
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["program"]["status"], "ACTIVE")
        self.assertEqual(len(body["items"]), 1)

    def test_mes_prevent_program_overlap(self):
        start = self.client.post("/api/turnos/start", json={
            "nombre": "Turno Overlap",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup",
            "operador": "Op",
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(start.status_code, 200)

        response = self.client.post("/api/program/save", json={
            "items": [
                {
                    "nombre": "A",
                    "inicio": "09:00",
                    "termino": "12:00",
                    "escuadria_cepilladora": "45x120",
                    "escuadria_sorter": "28x90",
                    "activo": True,
                },
                {
                    "nombre": "B",
                    "inicio": "11:00",
                    "termino": "13:00",
                    "escuadria_cepilladora": "45x120",
                    "escuadria_sorter": "28x90",
                    "activo": True,
                }
            ]
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Traslape", response.json()["error"])

    def test_mes_cross_midnight_shift_accepts_valid_segment(self):
        start = self.client.post("/api/turnos/start", json={
            "nombre": "Turno Noche",
            "inicio": "20:00",
            "termino": "08:00",
            "colacion": "01:00",
            "supervisor": "Sup",
            "operador": "Op",
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(start.status_code, 200)

        response = self.client.post("/api/program/save", json={
            "items": [
                {
                    "nombre": "Noche 1",
                    "inicio": "21:00",
                    "termino": "02:00",
                    "escuadria_cepilladora": "45x120",
                    "escuadria_sorter": "28x90",
                    "activo": True,
                }
            ]
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(response.status_code, 200)

    def test_mes_history_after_close(self):
        start = self.client.post("/api/turnos/start", json={
            "nombre": "Turno Hist",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup",
            "operador": "Op",
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(start.status_code, 200)
        close = self.client.post("/api/turnos/close", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(close.status_code, 200)
        hist = self.client.get("/api/turnos/history", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(hist.status_code, 200)
        self.assertGreaterEqual(len(hist.json().get("history", [])), 1)

    def test_legacy_shift_endpoint_prefers_mes_source(self):
        start = self.client.post("/api/turnos/start", json={
            "nombre": "Turno Legacy",
            "inicio": "08:00",
            "termino": "20:00",
            "colacion": "13:00",
            "supervisor": "Sup",
            "operador": "Op",
        }, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(start.status_code, 200)
        cfg = self.client.get("/api/config/shift", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(cfg.status_code, 200)
        self.assertEqual(cfg.json().get("source"), "shift_instances")

    def test_postgres_supervisores_flow(self):
        # 1. Post a new supervisor
        sup_payload = {"nombre": "Supervisor Test PG"}
        post_resp = self.client.post(
            "/api/config/supervisores", 
            json=sup_payload, 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(post_resp.status_code, 200)
        self.assertEqual(post_resp.json()["status"], "ok")

        # 2. Get supervisores and verify
        get_resp = self.client.get(
            "/api/config/supervisores", 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(get_resp.status_code, 200)
        names = [s["nombre"] for s in get_resp.json()]
        self.assertIn("Supervisor Test PG", names)

    def test_postgres_operadores_flow(self):
        # 1. Post a new operator
        op_payload = {"nombre": "Operador Test PG"}
        post_resp = self.client.post(
            "/api/config/operadores", 
            json=op_payload, 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(post_resp.status_code, 200)
        self.assertEqual(post_resp.json()["status"], "ok")

        # 2. Get operadores and verify
        get_resp = self.client.get(
            "/api/config/operadores", 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(get_resp.status_code, 200)
        names = [o["nombre"] for o in get_resp.json()]
        self.assertIn("Operador Test PG", names)

    def test_postgres_productos_flow(self):
        # 1. Post a new product for CEPILLADORA
        prod_payload1 = {
            "nombre": "Producto Cepilladora PG",
            "mercado": "EXPORTACION",
            "linea": "CEPILLADORA"
        }
        post_resp1 = self.client.post(
            "/api/config/productos", 
            json=prod_payload1, 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(post_resp1.status_code, 200)

        # 2. Post a new product for SORTER
        prod_payload2 = {
            "nombre": "Producto Sorter PG",
            "mercado": "MERCADO INTERNO",
            "linea": "SORTER"
        }
        post_resp2 = self.client.post(
            "/api/config/productos", 
            json=prod_payload2, 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(post_resp2.status_code, 200)

        # 3. Get all products and verify
        get_resp_all = self.client.get(
            "/api/config/productos", 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(get_resp_all.status_code, 200)
        names = [p["nombre"] for p in get_resp_all.json()]
        self.assertIn("Producto Cepilladora PG", names)
        self.assertIn("Producto Sorter PG", names)

        # 4. Get products filtered by CEPILLADORA
        get_resp_cep = self.client.get(
            "/api/config/productos?linea=CEPILLADORA", 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(get_resp_cep.status_code, 200)
        names_cep = [p["nombre"] for p in get_resp_cep.json()]
        self.assertIn("Producto Cepilladora PG", names_cep)
        self.assertNotIn("Producto Sorter PG", names_cep)

        # 5. Invalid line should return 400
        get_resp_invalid = self.client.get(
            "/api/config/productos?linea=INVALIDA", 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(get_resp_invalid.status_code, 400)

    def test_postgres_escuadrias_flow(self):
        # 1. Post a new size
        esc_payload = {
            "codigo": "45x120_PG",
            "espesor_mm": 45.0,
            "ancho_mm": 120.0,
            "potencial_lpm": 125.0
        }
        post_resp = self.client.post(
            "/api/config/escuadrias", 
            json=esc_payload, 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(post_resp.status_code, 200)
        self.assertEqual(post_resp.json()["status"], "ok")

        # 2. Get sizes and verify
        get_resp = self.client.get(
            "/api/config/escuadrias", 
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(get_resp.status_code, 200)
        codes = [e["codigo"] for e in get_resp.json()]
        self.assertIn("45x120_PG", codes)

        # 3. Verify values
        matched = [e for e in get_resp.json() if e["codigo"] == "45x120_PG"][0]
        self.assertEqual(matched["espesor_mm"], 45.0)
        self.assertEqual(matched["ancho_mm"], 120.0)
        self.assertEqual(matched["potencial_lpm"], 125.0)

    def test_postgres_db_error_get(self):
        import unittest.mock as mock
        # Mock get_postgres_conn to return None to trigger RuntimeError in repo
        with mock.patch("repositories.postgres_config_repository.get_postgres_conn", return_value=None):
            response = self.client.get(
                "/api/config/supervisores", 
                headers={"X-API-Key": "test-secret-key"}
            )
            self.assertEqual(response.status_code, 500)
            self.assertIn("Error interno al obtener los supervisores", response.json()["detail"])

    def test_postgres_db_error_post(self):
        import unittest.mock as mock
        # Mock get_postgres_conn to return None to trigger RuntimeError in repo
        with mock.patch("repositories.postgres_config_repository.get_postgres_conn", return_value=None):
            response = self.client.post(
                "/api/config/supervisores", 
                json={"nombre": "Supervisor Fail PG"}, 
                headers={"X-API-Key": "test-secret-key"}
            )
            self.assertEqual(response.status_code, 500)
            self.assertIn("Error interno al registrar el supervisor", response.json()["detail"])

    def test_postgres_turnos_programas_endpoints(self):
        import core.postgres as postgres_core
        conn = postgres_core.get_postgres_conn()
        if conn is None:
            self.skipTest("PostgreSQL no disponible")
        
        # Clean turnos
        with conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM turnos;")
        conn.close()

        # 1. Test current / active endpoints before creating a shift
        resp = self.client.get("/api/turnos/current", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.json()["shift"])

        resp = self.client.get("/api/turnos/active", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.json()["shift"])

        # Fetch supervisor & operador
        resp_sup = self.client.get("/api/config/supervisores", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(resp_sup.status_code, 200)
        sups = resp_sup.json()
        if not sups:
            self.client.post("/api/config/supervisores", json={"nombre": "Sup Endpoint Test"}, headers={"X-API-Key": "test-secret-key"})
            sups = self.client.get("/api/config/supervisores", headers={"X-API-Key": "test-secret-key"}).json()
        id_supervisor = sups[0]["id_supervisor"]

        resp_op = self.client.get("/api/config/operadores", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(resp_op.status_code, 200)
        ops = resp_op.json()
        if not ops:
            self.client.post("/api/config/operadores", json={"nombre": "Op Endpoint Test"}, headers={"X-API-Key": "test-secret-key"})
            ops = self.client.get("/api/config/operadores", headers={"X-API-Key": "test-secret-key"}).json()
        id_operador = ops[0]["id_operador"]

        # Create Turno
        turno_payload = {
            "fecha_turno": "2026-06-12",
            "turno": "T1",
            "jornada": "DIA",
            "id_supervisor": id_supervisor,
            "id_operador": id_operador,
            "hora_inicio": "2026-06-12T08:00:00",
            "hora_fin": "2026-06-12T20:00:00",
            "estado": "ACTIVO",
            "observaciones": "Turno test endpoints"
        }
        create_resp = self.client.post("/api/turnos", json=turno_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(create_resp.status_code, 200)
        self.assertEqual(create_resp.json()["status"], "ok")
        id_turno = create_resp.json()["id_turno"]

        # Verify current & active
        resp = self.client.get("/api/turnos/current", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["shift"]["id_turno"], id_turno)

        # Update Turno
        update_payload = {"observaciones": "Observaciones editadas"}
        update_resp = self.client.put(f"/api/turnos/{id_turno}", json=update_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(update_resp.status_code, 200)

        # Create Program
        resp_esc = self.client.get("/api/config/escuadrias", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(resp_esc.status_code, 200)
        escs = resp_esc.json()
        if not escs:
            self.client.post("/api/config/escuadrias", json={"codigo": "Esc_Endpoint_Test", "potencial_lpm": 100.0}, headers={"X-API-Key": "test-secret-key"})
            escs = self.client.get("/api/config/escuadrias", headers={"X-API-Key": "test-secret-key"}).json()
        id_escuadria = escs[0]["id_escuadria"]

        resp_prod = self.client.get("/api/config/productos", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(resp_prod.status_code, 200)
        prods = resp_prod.json()
        if not prods:
            self.client.post("/api/config/productos", json={"nombre": "Prod Endpoint Test", "mercado": "EXPORT", "linea": "AMBAS"}, headers={"X-API-Key": "test-secret-key"})
            prods = self.client.get("/api/config/productos", headers={"X-API-Key": "test-secret-key"}).json()
        id_producto = prods[0]["id_producto"]

        prog_payload = {
            "id_turno": id_turno,
            "orden_programa": 1,
            "estado": "ACTIVO",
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
        create_prog_resp = self.client.post(f"/api/turnos/{id_turno}/programas", json=prog_payload, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(create_prog_resp.status_code, 200)
        id_programa = create_prog_resp.json()["id_programa"]

        # Get programas for turno
        list_resp = self.client.get(f"/api/turnos/{id_turno}/programas", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(len(list_resp.json()["programas"]), 1)

        # Get current program
        curr_prog_resp = self.client.get("/api/program/current", headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(curr_prog_resp.status_code, 200)
        self.assertEqual(curr_prog_resp.json()["program"]["id_programa"], id_programa)

        # Close program
        close_prog_resp = self.client.post(f"/api/programas/{id_programa}/close", json={"hora_fin": "2026-06-12T12:00:00"}, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(close_prog_resp.status_code, 200)

        # Close turno
        close_turno_resp = self.client.post(f"/api/turnos/{id_turno}/close", json={"hora_fin": "2026-06-12T20:00:00", "observaciones": "Cierre test"}, headers={"X-API-Key": "test-secret-key"})
        self.assertEqual(close_turno_resp.status_code, 200)

if __name__ == "__main__":
    unittest.main()
