import psycopg
from psycopg.rows import dict_row
from core.postgres import get_postgres_conn
from core.logging import logger

def init_postgres_tables() -> None:
    """
    Crea las tablas de configuración necesarias en PostgreSQL si no existen,
    respetando exactamente el esquema de base de datos industrial de Drymill 2.0.
    """
    conn = get_postgres_conn()
    if conn is None:
        logger.warning("No se pudo conectar a PostgreSQL para inicializar las tablas de configuración.")
        return
    try:
        with conn:
            with conn.cursor() as cur:
                # Habilitar extensión pgcrypto para uuid si es necesario
                try:
                    cur.execute("CREATE EXTENSION IF NOT EXISTS \"pgcrypto\";")
                except Exception:
                    pass

                # Tabla de supervisores
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS supervisores (
                        id_supervisor UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        nombre VARCHAR(255) NOT NULL,
                        activo BOOLEAN NOT NULL DEFAULT TRUE,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        CONSTRAINT uq_supervisores_nombre UNIQUE (nombre)
                    );
                """)
                # Tabla de operadores
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS operadores (
                        id_operador UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        nombre VARCHAR(255) NOT NULL,
                        activo BOOLEAN NOT NULL DEFAULT TRUE,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        CONSTRAINT uq_operadores_nombre UNIQUE (nombre)
                    );
                """)
                # Tabla de productos
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS productos (
                        id_producto UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        nombre VARCHAR(255) NOT NULL,
                        mercado VARCHAR(255) NOT NULL,
                        linea VARCHAR(255) NOT NULL,
                        activo BOOLEAN NOT NULL DEFAULT TRUE,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        CONSTRAINT uq_productos_nombre_mercado_linea UNIQUE (nombre, mercado, linea),
                        CONSTRAINT chk_productos_linea CHECK (linea IN ('CEPILLADORA', 'SORTER', 'AMBAS'))
                    );
                """)
                # Tabla de escuadrias
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS escuadrias (
                        id_escuadria UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        codigo VARCHAR(255) NOT NULL,
                        espesor_mm NUMERIC,
                        ancho_mm NUMERIC,
                        potencial_lpm NUMERIC NOT NULL,
                        activo BOOLEAN NOT NULL DEFAULT TRUE,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                        CONSTRAINT uq_escuadrias_codigo UNIQUE (codigo),
                        CONSTRAINT chk_escuadrias_potencial CHECK (potencial_lpm >= 0),
                        CONSTRAINT chk_escuadrias_espesor CHECK (espesor_mm IS NULL OR espesor_mm > 0),
                        CONSTRAINT chk_escuadrias_ancho CHECK (ancho_mm IS NULL OR ancho_mm > 0)
                    );
                """)
        logger.info("Tablas de configuración de PostgreSQL validadas/creadas correctamente con sus constraints.")
    except Exception as e:
        logger.error("Error al inicializar las tablas de PostgreSQL: %s", e, exc_info=True)
    finally:
        conn.close()

# Inicialización automática de las tablas al cargar el módulo
init_postgres_tables()

def get_supervisores() -> list[dict]:
    """
    Obtiene todos los supervisores activos de PostgreSQL.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT id_supervisor::text, nombre, activo FROM supervisores WHERE activo = TRUE ORDER BY nombre;"
                )
                return cur.fetchall()
    except Exception as e:
        logger.error("Error en get_supervisores(): %s", e)
        raise
    finally:
        conn.close()

def get_operadores() -> list[dict]:
    """
    Obtiene todos los operadores activos de PostgreSQL.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT id_operador::text, nombre, activo FROM operadores WHERE activo = TRUE ORDER BY nombre;"
                )
                return cur.fetchall()
    except Exception as e:
        logger.error("Error en get_operadores(): %s", e)
        raise
    finally:
        conn.close()

def get_productos(linea: str | None = None) -> list[dict]:
    """
    Obtiene los productos activos de PostgreSQL, opcionalmente filtrados por línea.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                if linea:
                    cur.execute(
                        "SELECT id_producto::text, nombre, mercado, linea, activo FROM productos WHERE activo = TRUE AND linea = %s ORDER BY nombre;",
                        (linea.strip().upper(),)
                    )
                else:
                    cur.execute(
                        "SELECT id_producto::text, nombre, mercado, linea, activo FROM productos WHERE activo = TRUE ORDER BY nombre;"
                    )
                return cur.fetchall()
    except Exception as e:
        logger.error("Error en get_productos(): %s", e)
        raise
    finally:
        conn.close()

def get_escuadrias() -> list[dict]:
    """
    Obtiene todas las escuadrias activas de PostgreSQL, convirtiendo campos numéricos a tipos nativos.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT id_escuadria::text, codigo, espesor_mm, ancho_mm, potencial_lpm, activo FROM escuadrias WHERE activo = TRUE ORDER BY codigo;"
                )
                results = cur.fetchall()
                # Conversión de valores Decimal de PostgreSQL a float nativo para compatibilidad JSON
                for r in results:
                    if r["espesor_mm"] is not None:
                        r["espesor_mm"] = float(r["espesor_mm"])
                    if r["ancho_mm"] is not None:
                        r["ancho_mm"] = float(r["ancho_mm"])
                    if r["potencial_lpm"] is not None:
                        r["potencial_lpm"] = float(r["potencial_lpm"])
                return results
    except Exception as e:
        logger.error("Error en get_escuadrias(): %s", e)
        raise
    finally:
        conn.close()

def get_escuadria_by_id(id_escuadria: str) -> Optional[dict]:
    """
    Obtiene una escuadría por su ID único desde PostgreSQL, convirtiendo campos numéricos a tipos nativos.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT id_escuadria, codigo, espesor_mm, ancho_mm, potencial_lpm, activo FROM escuadrias WHERE id_escuadria = %s;",
                    (id_escuadria,)
                )
                row = cur.fetchone()
                if row:
                    if row["espesor_mm"] is not None:
                        row["espesor_mm"] = float(row["espesor_mm"])
                    if row["ancho_mm"] is not None:
                        row["ancho_mm"] = float(row["ancho_mm"])
                    if row["potencial_lpm"] is not None:
                        row["potencial_lpm"] = float(row["potencial_lpm"])
                return row
    except Exception as e:
        logger.error("Error en get_escuadria_by_id(): %s", e)
        raise
    finally:
        conn.close()

def create_supervisor(nombre: str) -> None:
    """
    Inserta un nuevo supervisor en PostgreSQL. Si ya existe, se reactiva y se actualiza updated_at.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO supervisores (nombre, activo, updated_at)
                    VALUES (%s, TRUE, NOW())
                    ON CONFLICT (nombre) DO UPDATE SET activo = TRUE, updated_at = NOW();
                    """,
                    (nombre.strip(),)
                )
    except Exception as e:
        logger.error("Error al crear supervisor '%s': %s", nombre, e)
        raise
    finally:
        conn.close()

def create_operador(nombre: str) -> None:
    """
    Inserta un nuevo operador en PostgreSQL. Si ya existe, se reactiva y se actualiza updated_at.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO operadores (nombre, activo, updated_at)
                    VALUES (%s, TRUE, NOW())
                    ON CONFLICT (nombre) DO UPDATE SET activo = TRUE, updated_at = NOW();
                    """,
                    (nombre.strip(),)
                )
    except Exception as e:
        logger.error("Error al crear operador '%s': %s", nombre, e)
        raise
    finally:
        conn.close()

def create_producto(nombre: str, mercado: str, linea: str) -> None:
    """
    Inserta un nuevo producto en PostgreSQL. Si existe, actualiza sus campos y lo reactiva.
    Valida y normaliza la línea a mayúsculas para cumplir con la restricción check chk_productos_linea.
    """
    linea_upper = linea.strip().upper()
    if linea_upper not in ('CEPILLADORA', 'SORTER', 'AMBAS'):
        raise ValueError(f"Línea '{linea}' no es válida.")

    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO productos (nombre, mercado, linea, activo, updated_at)
                    VALUES (%s, %s, %s, TRUE, NOW())
                    ON CONFLICT (nombre, mercado, linea) DO UPDATE SET
                        activo = TRUE,
                        updated_at = NOW();
                    """,
                    (nombre.strip(), mercado.strip(), linea_upper)
                )
    except Exception as e:
        logger.error("Error al crear producto '%s': %s", nombre, e)
        raise
    finally:
        conn.close()

def create_escuadria(codigo: str, espesor_mm: float | None, ancho_mm: float | None, potencial_lpm: float) -> None:
    """
    Inserta una nueva escuadria en PostgreSQL. Si ya existe, actualiza sus campos y la reactiva.
    """
    conn = get_postgres_conn()
    if conn is None:
        raise RuntimeError("No se pudo establecer conexión con la base de datos PostgreSQL.")
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO escuadrias (codigo, espesor_mm, ancho_mm, potencial_lpm, activo, updated_at)
                    VALUES (%s, %s, %s, %s, TRUE, NOW())
                    ON CONFLICT (codigo) DO UPDATE SET
                        espesor_mm = EXCLUDED.espesor_mm,
                        ancho_mm = EXCLUDED.ancho_mm,
                        potencial_lpm = EXCLUDED.potencial_lpm,
                        activo = TRUE,
                        updated_at = NOW();
                    """,
                    (codigo.strip(), espesor_mm, ancho_mm, potencial_lpm)
                )
    except Exception as e:
        logger.error("Error al crear escuadria '%s': %s", codigo, e)
        raise
    finally:
        conn.close()
