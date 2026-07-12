import psycopg
from core.config import (
    POSTGRES_HOST,
    POSTGRES_PORT,
    POSTGRES_DB,
    POSTGRES_USER,
    POSTGRES_PASSWORD,
)
from core.logging import logger

def get_postgres_conn() -> psycopg.Connection:
    """
    Establece y retorna una conexión a la base de datos PostgreSQL.
    
    Utiliza las credenciales y parámetros de configuración definidos en core/config.py.
    En caso de error al intentar conectar, registra el error detalladamente en los logs
    y retorna None, permitiendo que la aplicación continúe con fallbacks si es necesario.
    """
    try:
        # Intentar conectar con un tiempo de espera de 5 segundos
        conn = psycopg.connect(
            host=POSTGRES_HOST,
            port=POSTGRES_PORT,
            dbname=POSTGRES_DB,
            user=POSTGRES_USER,
            password=POSTGRES_PASSWORD,
            connect_timeout=5
        )
        logger.info(
            "Conexión establecida con PostgreSQL en %s:%s/%s de manera exitosa",
            POSTGRES_HOST,
            POSTGRES_PORT,
            POSTGRES_DB
        )
        return conn
    except psycopg.OperationalError as e:
        logger.error(
            "Falla de conexión (OperationalError) a PostgreSQL en %s:%s/%s: %s",
            POSTGRES_HOST,
            POSTGRES_PORT,
            POSTGRES_DB,
            e
        )
        return None
    except Exception as e:
        logger.error(
            "Error inesperado al conectar a PostgreSQL en %s:%s/%s: %s",
            POSTGRES_HOST,
            POSTGRES_PORT,
            POSTGRES_DB,
            e,
            exc_info=True
        )
        return None
