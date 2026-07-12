import uuid
from datetime import datetime, date
from decimal import Decimal
from typing import Optional, List, Dict, Any
import psycopg
from psycopg.rows import dict_row
from core.postgres import get_postgres_conn
from core.logging import logger
from .postgres_programa_maquinas_repository import create_programa_maquina, list_maquinas_by_programa

def _clean_uuid(val: Any) -> Optional[str]:
    """
    Limpia y valida un identificador UUID, convirtiendo cadenas vacías en None.
    """
    if not val:
        return None
    val_str = str(val).strip()
    if val_str == "":
        return None
    return val_str

def _serialize_row(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Convierte tipos especiales de PostgreSQL (UUID, datetime, Decimal)
    a tipos nativos de Python para asegurar la correcta serialización a JSON.
    """
    if not row:
        return None
    res = {}
    for k, v in row.items():
        if isinstance(v, uuid.UUID):
            res[k] = str(v)
        elif isinstance(v, (datetime, date)):
            res[k] = v.isoformat()
        elif isinstance(v, Decimal):
            res[k] = float(v)
        else:
            res[k] = v
    return res

def _serialize_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Aplica _serialize_row a una lista de registros.
    """
    return [r for r in (_serialize_row(row) for row in rows) if r is not None]

def create_programa(data: Dict[str, Any]) -> str:
    """
    Crea un nuevo programa en PostgreSQL para el turno especificado,
    y guarda la configuración de sus dos máquinas asociadas.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    
    id_turno = _clean_uuid(data.get("id_turno"))
    if not id_turno:
        raise ValueError("El id_turno es un campo obligatorio para registrar un programa.")
        
    orden_programa = data.get("orden_programa")
    potencial_lpm = data.get("potencial_lpm", 0.0)
    hora_inicio = data.get("hora_inicio")
    hora_fin = data.get("hora_fin")
    hora_colacion = data.get("hora_colacion")
    estado = data.get("estado", "BORRADOR")
    observaciones = data.get("observaciones")
    creado_por = data.get("creado_por")
    actualizado_por = data.get("actualizado_por")

    maquinas = data.get("maquinas", [])
    if len(maquinas) != 2:
        raise ValueError("Se requieren exactamente dos máquinas (CEPILLADORA y SORTER) para crear un programa.")

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO programas (
                        id_turno, orden_programa, potencial_lpm,
                        hora_inicio, hora_fin, hora_colacion, estado, observaciones, creado_por, actualizado_por
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id_programa;
                    """,
                    (
                        id_turno,
                        orden_programa,
                        potencial_lpm,
                        hora_inicio,
                        hora_fin,
                        hora_colacion,
                        estado,
                        observaciones,
                        creado_por,
                        actualizado_por,
                    )
                )
                res = cur.fetchone()
                id_prog = str(res[0])
                
                # Inserción de máquinas asociadas
                for maq in maquinas:
                    maquina_data = {
                        "programa_id": id_prog,
                        "maquina": maq.get("maquina"),
                        "escuadria_id": _clean_uuid(maq.get("escuadria_id")),
                        "producto_id": _clean_uuid(maq.get("producto_id")),
                        "potencial_lpm": maq.get("potencial_lpm"),
                        "porcentaje_aporte": maq.get("porcentaje_aporte"),
                        "activo": maq.get("activo", True),
                    }
                    create_programa_maquina(maquina_data, conn=conn)
                
                return id_prog
    except Exception as e:
        logger.error("Error en create_programa(): %s", e)
        raise
    finally:
        conn.close()

def get_programa_activo_by_turno(id_turno: str) -> Optional[Dict[str, Any]]:
    """
    Obtiene el programa activo ('ACTIVO') para un turno específico,
    leyendo la vista vw_programas_detalle para devolver la información enriquecida.
    """
    id_turno_clean = _clean_uuid(id_turno)
    if not id_turno_clean:
        return None
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT v.*, p.observaciones, p.creado_por, p.actualizado_por, p.created_at, p.updated_at
                    FROM vw_programas_detalle v
                    JOIN programas p ON p.id_programa = v.id_programa
                    WHERE v.id_turno = %s AND v.estado = 'ACTIVO'
                    LIMIT 1;
                    """,
                    (id_turno_clean,)
                )
                row = cur.fetchone()
                if row:
                    programa = _serialize_row(row)
                    maquinas = list_maquinas_by_programa(programa.get("id_programa"))
                    programa["maquinas"] = maquinas
                    return programa
                return None
    except Exception as e:
        logger.error("Error en get_programa_activo_by_turno(): %s", e)
        raise
    finally:
        conn.close()

def get_programa_by_id(id_programa: str) -> Optional[Dict[str, Any]]:
    """
    Obtiene un programa por su ID único, uniendo la vista vw_programas_detalle 
    y la tabla programas para devolver la información enriquecida.
    """
    id_prog_clean = _clean_uuid(id_programa)
    if not id_prog_clean:
        return None
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT v.*, p.observaciones, p.creado_por, p.actualizado_por, p.created_at, p.updated_at
                    FROM vw_programas_detalle v
                    JOIN programas p ON p.id_programa = v.id_programa
                    WHERE v.id_programa = %s;
                    """,
                    (id_prog_clean,)
                )
                row = cur.fetchone()
                if row:
                    programa = _serialize_row(row)
                    maquinas = list_maquinas_by_programa(id_prog_clean)
                    programa["maquinas"] = maquinas
                    return programa
                return None
    except Exception as e:
        logger.error("Error en get_programa_by_id(): %s", e)
        raise
    finally:
        conn.close()

def list_programas_by_turno(id_turno: str) -> List[Dict[str, Any]]:
    """
    Lista todos los programas asociados a un turno específico,
    leyendo la vista vw_programas_detalle y ordenándolos por su número de orden.
    """
    id_turno_clean = _clean_uuid(id_turno)
    if not id_turno_clean:
        return []
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT v.*, p.observaciones, p.creado_por, p.actualizado_por, p.created_at, p.updated_at
                    FROM vw_programas_detalle v
                    JOIN programas p ON p.id_programa = v.id_programa
                    WHERE v.id_turno = %s
                    ORDER BY v.orden_programa ASC;
                    """,
                    (id_turno_clean,)
                )
                rows = cur.fetchall()
                programas = _serialize_rows(rows)
                for prog in programas:
                    prog_id = prog.get("id_programa")
                    prog["maquinas"] = list_maquinas_by_programa(prog_id)
                return programas
    except Exception as e:
        logger.error("Error en list_programas_by_turno(): %s", e)
        raise
    finally:
        conn.close()

def update_programa(id_programa: str, data: Dict[str, Any]) -> None:
    """
    Actualiza la información de un programa en PostgreSQL.
    Mantiene intactos los valores antiguos en caso de campos omitidos o nulos.
    """
    current = get_programa_by_id(id_programa)
    if not current:
        raise ValueError(f"No se encontró el programa con ID {id_programa}")
    
    id_turno = _clean_uuid(data.get("id_turno")) or current.get("id_turno")
    orden_programa = data.get("orden_programa") if "orden_programa" in data else current.get("orden_programa")
    potencial_lpm = data.get("potencial_lpm") if "potencial_lpm" in data else current.get("potencial_lpm")
    
    hora_inicio = data.get("hora_inicio") or current.get("hora_inicio")
    hora_fin = data.get("hora_fin") if "hora_fin" in data else current.get("hora_fin")
    hora_colacion = data.get("hora_colacion") if "hora_colacion" in data else current.get("hora_colacion")
    estado = data.get("estado") or current.get("estado")
    observaciones = data.get("observaciones") if "observaciones" in data else current.get("observaciones")
    actualizado_por = data.get("actualizado_por") if "actualizado_por" in data else current.get("actualizado_por")
    
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE programas
                    SET id_turno = %s,
                        orden_programa = %s,
                        potencial_lpm = %s,
                        hora_inicio = %s,
                        hora_fin = %s,
                        hora_colacion = %s,
                        estado = %s,
                        observaciones = %s,
                        actualizado_por = %s,
                        updated_at = NOW()
                    WHERE id_programa = %s;
                    """,
                    (
                        id_turno,
                        orden_programa,
                        potencial_lpm,
                        hora_inicio,
                        hora_fin,
                        hora_colacion,
                        estado,
                        observaciones,
                        actualizado_por,
                        id_programa
                    )
                )
                
                # Si se provee la lista de máquinas en la actualización, reemplazar por completo
                if "maquinas" in data:
                    maquinas = data["maquinas"]
                    if len(maquinas) != 2:
                        raise ValueError("Se requieren exactamente dos máquinas (CEPILLADORA y SORTER) para actualizar el programa.")
                    
                    cur.execute("DELETE FROM programa_maquinas WHERE programa_id = %s;", (id_programa,))
                    for maq in maquinas:
                        cur.execute(
                            """
                            INSERT INTO programa_maquinas (
                                programa_id, maquina, escuadria_id, producto_id, potencial_lpm, porcentaje_aporte, activo
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s);
                            """,
                            (
                                id_programa,
                                maq.get("maquina"),
                                _clean_uuid(maq.get("escuadria_id")),
                                _clean_uuid(maq.get("producto_id")),
                                maq.get("potencial_lpm"),
                                maq.get("porcentaje_aporte"),
                                maq.get("activo", True)
                            )
                        )
    except Exception as e:
        logger.error("Error en update_programa(): %s", e)
        raise
    finally:
        conn.close()

def close_programa(id_programa: str, hora_fin: Any) -> None:
    """
    Cierra un programa específico actualizando su estado a 'CERRADO' y registrando la hora de término real.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE programas
                    SET estado = 'CERRADO',
                        hora_fin = %s,
                        updated_at = NOW()
                    WHERE id_programa = %s;
                    """,
                    (hora_fin, id_programa)
                )
    except Exception as e:
        logger.error("Error en close_programa(): %s", e)
        raise
    finally:
        conn.close()

def get_programas_detalle_by_turno(id_turno: str) -> List[Dict[str, Any]]:
    """
    Devuelve los programas con su información enriquecida leyendo directamente
    de la vista vw_programas_detalle para un turno determinado.
    """
    id_turno_clean = _clean_uuid(id_turno)
    if not id_turno_clean:
        return []
        
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT v.*, p.observaciones, p.creado_por, p.actualizado_por, p.created_at, p.updated_at
                    FROM vw_programas_detalle v
                    JOIN programas p ON p.id_programa = v.id_programa
                    WHERE v.id_turno = %s 
                    ORDER BY v.orden_programa ASC;
                    """,
                    (id_turno_clean,)
                )
                rows = cur.fetchall()
                programas = _serialize_rows(rows)
                for prog in programas:
                    prog_id = prog.get("id_programa")
                    prog["maquinas"] = list_maquinas_by_programa(prog_id)
                return programas
    except Exception as e:
        logger.error("Error en get_programas_detalle_by_turno(): %s", e)
        raise
    finally:
        conn.close()
