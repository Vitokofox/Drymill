import os
import sys
import unittest
from datetime import datetime, date, timedelta

# Add app/backend to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app", "backend")))

os.environ["API_KEY"] = "test-secret-key"
os.environ["ALLOW_CLIENT_KEY_ENDPOINT"] = "true"
os.environ["APP_ENV"] = "development"
os.environ["BYPASS_AUTO_CLOSE"] = "true"

from repositories.postgres_config_repository import (
    create_supervisor, create_operador, create_escuadria, create_producto
)
from repositories.postgres_turno_repository import get_turno_by_id
from repositories.postgres_programa_repository import get_programa_by_id
import services.turno_programa_service as tp_srv
import core.postgres as postgres_core

class TestTurnoProgramaService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Asegurar de que la base de datos PostgreSQL está accesible
        conn = postgres_core.get_postgres_conn()
        if conn is None:
            raise unittest.SkipTest("PostgreSQL no está disponible para pruebas locales.")
        conn.close()

    def setUp(self):
        # Inicializar foreign keys necesarias
        create_supervisor("Sup Service Test")
        create_operador("Op Service Test")
        create_producto("Prod_Service_Test", "EXPORT", "AMBAS")
        create_escuadria("Esc_38x100_Serv", 38.0, 100.0, 120.0)
        create_escuadria("Esc_20x99_Serv", 20.0, 99.0, 160.0)
        create_escuadria("Esc_46_Serv", 20.0, 99.0, 46.0)
        create_escuadria("Esc_80_Serv", 20.0, 99.0, 80.0)
        create_escuadria("Esc_40_Serv", 20.0, 99.0, 40.0)

        # Obtener los UUIDs
        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id_supervisor FROM supervisores WHERE nombre = 'Sup Service Test';")
                self.id_supervisor = str(cur.fetchone()[0])
                cur.execute("SELECT id_operador FROM operadores WHERE nombre = 'Op Service Test';")
                self.id_operador = str(cur.fetchone()[0])
                cur.execute("SELECT id_producto FROM productos WHERE nombre = 'Prod_Service_Test';")
                self.id_producto = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_38x100_Serv';")
                self.id_escuadria_38 = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_20x99_Serv';")
                self.id_escuadria_20 = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_46_Serv';")
                self.id_escuadria_46 = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_80_Serv';")
                self.id_escuadria_80 = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = 'Esc_40_Serv';")
                self.id_escuadria_40 = str(cur.fetchone()[0])
        conn.close()

        # Limpiar turnos existentes para evitar conflictos
        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM turnos;")
        conn.close()

    def test_single_active_turno(self):
        # Crear un turno activo
        t1_data = {
            "fecha_turno": date(2026, 6, 12),
            "turno": "T1",
            "jornada": "DIA",
            "id_supervisor": self.id_supervisor,
            "id_operador": self.id_operador,
            "hora_inicio": datetime(2026, 6, 12, 8, 0),
            "hora_fin": datetime(2026, 6, 12, 20, 0),
            "estado": "ACTIVO"
        }
        id_t1 = tp_srv.crear_turno(t1_data)
        self.assertIsNotNone(id_t1)

        # Intentar crear otro turno activo al mismo tiempo -> Debería fallar
        t2_data = {
            "fecha_turno": date(2026, 6, 12),
            "turno": "T2",
            "jornada": "NOCHE",
            "id_supervisor": self.id_supervisor,
            "id_operador": self.id_operador,
            "hora_inicio": datetime(2026, 6, 12, 20, 0),
            "hora_fin": datetime(2026, 6, 13, 8, 0),
            "estado": "ACTIVO"
        }
        with self.assertRaises(ValueError) as context:
            tp_srv.crear_turno(t2_data)
        self.assertIn("Ya existe un turno activo", str(context.exception))

    def test_program_lifecycle_and_business_rules(self):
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

        # 2. Crear primer programa (Regla 2: inicia automáticamente con hora_inicio del turno)
        p1_data = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 10, 0), # Debería ser sobreescrito a las 08:00
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_38,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": self.id_escuadria_38,
                    "producto_id": self.id_producto
                }
            ]
        }
        id_p1 = tp_srv.crear_programa(id_turno, p1_data)
        p1 = get_programa_by_id(id_p1)
        self.assertEqual(p1["hora_inicio"][:19], "2026-06-12T08:00:00")
        self.assertEqual(p1["potencial_lpm"], 120.0)

        # 3. Crear segundo programa (Regla 3: cierra el anterior con su hora_inicio)
        # CEP = 120 LPM (70%), SORT = 160 LPM (30%) => 120 * 0.7 + 160 * 0.3 = 84 + 48 = 132 LPM
        p2_data = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 11, 0),
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_38,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": self.id_escuadria_20,
                    "producto_id": self.id_producto
                }
            ]
        }
        id_p2 = tp_srv.crear_programa(id_turno, p2_data)
        
        # Verificar que p1 se cerró a las 11:00
        p1_closed = get_programa_by_id(id_p1)
        self.assertEqual(p1_closed["estado"], "CERRADO")
        self.assertEqual(p1_closed["hora_fin"][:19], "2026-06-12T11:00:00")

        # Validar potencial ponderado calculado
        p2 = get_programa_by_id(id_p2)
        self.assertEqual(p2["potencial_lpm"], 132.0)

        # 4. Validar límites de inicio (Regla 6)
        p3_bad_start = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 7, 59),
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_38,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": self.id_escuadria_38,
                    "producto_id": self.id_producto
                }
            ]
        }
        with self.assertRaises(ValueError) as context:
            tp_srv.crear_programa(id_turno, p3_bad_start)
        self.assertIn("no puede ser menor", str(context.exception))

        # Programa terminando después del turno (Regla 7) -> Falla
        p3_bad_end = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 12, 0),
            "hora_fin": datetime(2026, 6, 12, 20, 1),
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_38,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": self.id_escuadria_38,
                    "producto_id": self.id_producto
                }
            ]
        }
        with self.assertRaises(ValueError) as context:
            tp_srv.crear_programa(id_turno, p3_bad_end)
        self.assertIn("no puede terminar después", str(context.exception))

        # 5. Regla 8: Cerrar turno cierra programa activo
        tp_srv.cerrar_turno(id_turno, {"hora_fin": datetime(2026, 6, 12, 20, 0), "observaciones": "Cierre test"})
        
        # Verificar que el turno está cerrado
        turno = get_turno_by_id(id_turno)
        self.assertEqual(turno["estado"], "CERRADO")

        # Verificar que p2 está cerrado con hora_fin del turno (20:00)
        p2_closed = get_programa_by_id(id_p2)
        self.assertEqual(p2_closed["estado"], "CERRADO")
        self.assertEqual(p2_closed["hora_fin"][:19], "2026-06-12T20:00:00")

    def test_new_potential_line_rules(self):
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

        # Caso 1: Cepilladora 46 LPM, Sorter 46 LPM
        # potencial_linea = 46 * 0.70 + 46 * 0.30 = 46
        p1_data = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 9, 0),
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_46,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": self.id_escuadria_46,
                    "producto_id": self.id_producto
                }
            ]
        }
        id_p1 = tp_srv.crear_programa(id_turno, p1_data)
        p1 = get_programa_by_id(id_p1)
        self.assertEqual(p1["potencial_lpm"], 46.0)

        # Caso 2: Cepilladora 80 LPM, Sorter 40 LPM
        # potencial_linea = 80 * 0.70 + 40 * 0.30 = 68
        p2_data = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 10, 0),
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_80,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": self.id_escuadria_40,
                    "producto_id": self.id_producto
                }
            ]
        }
        id_p2 = tp_srv.crear_programa(id_turno, p2_data)
        p2 = get_programa_by_id(id_p2)
        self.assertEqual(p2["potencial_lpm"], 68.0)
        
        # Caso 3: Validar error si falta una maquina o hay duplicado
        p3_bad_data = {
            "estado": "ACTIVO",
            "hora_inicio": datetime(2026, 6, 12, 11, 0),
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_80,
                    "producto_id": self.id_producto
                },
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": self.id_escuadria_40,
                    "producto_id": self.id_producto
                }
            ]
        }
        with self.assertRaises(ValueError):
            tp_srv.crear_programa(id_turno, p3_bad_data)

if __name__ == "__main__":
    unittest.main()
