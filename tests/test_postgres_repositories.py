import os
import sys
import unittest
from datetime import datetime, date

# Add app/backend to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app", "backend")))

os.environ["API_KEY"] = "test-secret-key"
os.environ["ALLOW_CLIENT_KEY_ENDPOINT"] = "true"
os.environ["APP_ENV"] = "development"
os.environ["BYPASS_AUTO_CLOSE"] = "true"

from repositories.postgres_config_repository import (
    create_supervisor, get_supervisores,
    create_operador, get_operadores,
    create_producto, get_productos,
    create_escuadria, get_escuadrias
)
from repositories.postgres_turno_repository import (
    create_turno, get_turno_activo, get_turno_by_id,
    update_turno, close_turno, list_turnos
)
from repositories.postgres_programa_repository import (
    create_programa, get_programa_activo_by_turno, get_programa_by_id,
    list_programas_by_turno, update_programa, close_programa,
    get_programas_detalle_by_turno
)
import core.postgres as postgres_core

class TestPostgresRepositories(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Asegurar de que la base de datos PostgreSQL está accesible
        conn = postgres_core.get_postgres_conn()
        if conn is None:
            raise unittest.SkipTest("PostgreSQL no está disponible para pruebas locales.")
        conn.close()

    def test_turno_and_programa_lifecycle(self):
        # 1. Asegurar configuraciones previas (para las llaves foráneas)
        create_supervisor("Super Repo Test")
        create_operador("Operador Repo Test")
        create_producto("Producto Repo Test", "EXPORT", "CEPILLADORA")
        create_escuadria("38x100_RepoTest", 38.0, 100.0, 90.0)

        # Obtener los registros para tener sus UUIDs
        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id_supervisor FROM supervisores WHERE nombre = 'Super Repo Test';")
                id_supervisor = str(cur.fetchone()[0])
                cur.execute("SELECT id_operador FROM operadores WHERE nombre = 'Operador Repo Test';")
                id_operador = str(cur.fetchone()[0])
                cur.execute("SELECT id_producto FROM productos WHERE nombre = 'Producto Repo Test';")
                id_producto = str(cur.fetchone()[0])
                cur.execute("SELECT id_escuadria FROM escuadrias WHERE codigo = '38x100_RepoTest';")
                id_escuadria = str(cur.fetchone()[0])
        conn.close()

        # 2. Test Turno Lifecycle
        fecha = date(2026, 6, 12)
        turno_val = "T1"
        
        # Eliminar registros previos con la misma combinación única y desactivar otros activos
        conn = postgres_core.get_postgres_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE turnos SET estado = 'CERRADO' WHERE estado = 'ACTIVO';")
                cur.execute("DELETE FROM turnos WHERE fecha_turno = %s AND turno = %s;", (fecha, turno_val))
        conn.close()

        turno_data = {
            "fecha_turno": fecha,
            "turno": turno_val,
            "jornada": "DIA",
            "id_supervisor": id_supervisor,
            "id_operador": id_operador,
            "hora_inicio": datetime(2026, 6, 12, 8, 0),
            "hora_fin": datetime(2026, 6, 12, 20, 0),
            "estado": "ACTIVO",
            "observaciones": "Turno inicial de prueba",
            "creado_por": "unittest",
            "actualizado_por": "unittest"
        }

        # create_turno
        id_turno = create_turno(turno_data)
        self.assertIsNotNone(id_turno)

        # get_turno_activo
        activo = get_turno_activo()
        self.assertIsNotNone(activo)
        self.assertEqual(activo["id_turno"], id_turno)

        # get_turno_by_id
        fetched = get_turno_by_id(id_turno)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["id_turno"], id_turno)
        self.assertEqual(fetched["estado"], "ACTIVO")

        # update_turno
        update_data = {
            "observaciones": "Observacion modificada",
            "estado": "ACTIVO"
        }
        update_turno(id_turno, update_data)
        fetched_updated = get_turno_by_id(id_turno)
        self.assertEqual(fetched_updated["observaciones"], "Observacion modificada")

        # 3. Test Programa Lifecycle
        prog_data = {
            "id_turno": id_turno,
            "orden_programa": 1,
            "potencial_lpm": 90.0,
            "hora_inicio": datetime(2026, 6, 12, 9, 0),
            "hora_fin": None,
            "estado": "ACTIVO",
            "observaciones": "Primer programa",
            "creado_por": "unittest",
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": id_escuadria,
                    "producto_id": id_producto,
                    "potencial_lpm": 90.0,
                    "porcentaje_aporte": 70.0,
                    "activo": True
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": id_escuadria,
                    "producto_id": id_producto,
                    "potencial_lpm": 90.0,
                    "porcentaje_aporte": 30.0,
                    "activo": True
                }
            ]
        }

        # create_programa
        id_programa = create_programa(prog_data)
        self.assertIsNotNone(id_programa)

        # get_programa_activo_by_turno
        prog_activo = get_programa_activo_by_turno(id_turno)
        self.assertIsNotNone(prog_activo)
        self.assertEqual(prog_activo["id_programa"], id_programa)
        self.assertEqual(prog_activo["producto_cepilladora"], "Producto Repo Test")
        self.assertEqual(prog_activo["escuadria_cepilladora"], "38x100_RepoTest")

        # get_programa_by_id
        prog_fetched = get_programa_by_id(id_programa)
        self.assertIsNotNone(prog_fetched)
        self.assertEqual(prog_fetched["id_programa"], id_programa)

        # list_programas_by_turno
        progs_list = list_programas_by_turno(id_turno)
        self.assertEqual(len(progs_list), 1)
        self.assertEqual(progs_list[0]["id_programa"], id_programa)

        # update_programa
        prog_update_data = {
            "observaciones": "Programa observado",
            "maquinas": [
                {
                    "maquina": "CEPILLADORA",
                    "escuadria_id": id_escuadria,
                    "producto_id": id_producto,
                    "potencial_lpm": 100.0,
                    "porcentaje_aporte": 70.0,
                    "activo": True
                },
                {
                    "maquina": "SORTER",
                    "escuadria_id": id_escuadria,
                    "producto_id": id_producto,
                    "potencial_lpm": 100.0,
                    "porcentaje_aporte": 30.0,
                    "activo": True
                }
            ]
        }
        update_programa(id_programa, prog_update_data)
        prog_updated_fetched = get_programa_by_id(id_programa)
        self.assertEqual(prog_updated_fetched["observaciones"], "Programa observado")
        self.assertEqual(len(prog_updated_fetched.get("maquinas", [])), 2)

        # get_programas_detalle_by_turno
        prog_detalles = get_programas_detalle_by_turno(id_turno)
        self.assertEqual(len(prog_detalles), 1)
        self.assertEqual(prog_detalles[0]["id_programa"], id_programa)
        self.assertEqual(prog_detalles[0]["producto_sorter"], "Producto Repo Test")

        # close_programa
        hora_cierre_prog = datetime(2026, 6, 12, 12, 0)
        close_programa(id_programa, hora_cierre_prog)
        prog_closed = get_programa_by_id(id_programa)
        self.assertEqual(prog_closed["estado"], "CERRADO")
        self.assertIsNotNone(prog_closed["hora_fin"])

        # close_turno
        hora_cierre_turno = datetime(2026, 6, 12, 20, 0)
        close_turno(id_turno, hora_cierre_turno, "Turno cerrado con exito")
        turno_closed = get_turno_by_id(id_turno)
        self.assertEqual(turno_closed["estado"], "CERRADO")
        self.assertEqual(turno_closed["observaciones"], "Turno cerrado con exito")

        # list_turnos
        turnos_list = list_turnos(limit=10)
        self.assertGreaterEqual(len(turnos_list), 1)
        ids = [t["id_turno"] for t in turnos_list]
        self.assertIn(id_turno, ids)

if __name__ == "__main__":
    unittest.main()
