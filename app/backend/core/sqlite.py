import sqlite3
import os
from contextlib import contextmanager
from core.config import INDICADORES_HISTORY_DB_FILE
from core.logging import db_logger

def init_indicadores_history_db() -> None:
    db_logger.info("Initializing SQLite indicators history database if needed")
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS indicadores_shift_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shift_signature TEXT NOT NULL,
                shift_date TEXT,
                shift_name TEXT,
                shift_start TEXT,
                shift_end TEXT,
                colacion TEXT,
                supervisor TEXT,
                operador TEXT,
                total_programs INTEGER NOT NULL DEFAULT 0,
                total_rows INTEGER NOT NULL DEFAULT 0,
                total_pieces INTEGER NOT NULL DEFAULT 0,
                archived_at TEXT NOT NULL,
                source TEXT,
                payload_json TEXT NOT NULL
            )
            """
        )
        # Safe migration for indicadores_shift_history
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(indicadores_shift_history)")
        columns = [row[1] for row in cursor.fetchall()]
        if "shift_instance_id" not in columns:
            conn.execute("ALTER TABLE indicadores_shift_history ADD COLUMN shift_instance_id INTEGER")
        if "production_program_id" not in columns:
            conn.execute("ALTER TABLE indicadores_shift_history ADD COLUMN production_program_id INTEGER")
        conn.commit()
    except Exception as e:
        db_logger.error(f"SQLite indicators table init failed: {e}", exc_info=True)
    finally:
        conn.close()

def init_speed_history_db() -> None:
    db_logger.info("Initializing SQLite speed history database if needed")
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS speed_bucket_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shift_signature TEXT NOT NULL,
                shift_date TEXT,
                shift_name TEXT,
                bucket_minutes INTEGER NOT NULL,
                bucket_start TEXT NOT NULL,
                bucket_end TEXT NOT NULL,
                program_id TEXT,
                program_name TEXT,
                escuadria_cepilladora TEXT,
                escuadria_sorter TEXT,
                real_lpm REAL NOT NULL DEFAULT 0,
                potential_lpm REAL NOT NULL DEFAULT 0,
                cumplimiento_percent REAL NOT NULL DEFAULT 0,
                pieces_count INTEGER NOT NULL DEFAULT 0,
                expected_pieces REAL NOT NULL DEFAULT 0,
                bmw_pieces_count INTEGER NOT NULL DEFAULT 0,
                bmr_pieces_count INTEGER NOT NULL DEFAULT 0,
                lug_fill_percent REAL NOT NULL DEFAULT 0,
                mongo_pieces_count INTEGER NOT NULL DEFAULT 0,
                top_product_id TEXT,
                top_product_name TEXT,
                created_at TEXT NOT NULL,
                payload_json TEXT
            )
            """
        )
        # Safe migration using PRAGMA table_info before ALTER TABLE
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(speed_bucket_history)")
        columns = [row[1] for row in cursor.fetchall()]
        
        migrations = [
            ("bmw_pieces_count", "ALTER TABLE speed_bucket_history ADD COLUMN bmw_pieces_count INTEGER NOT NULL DEFAULT 0"),
            ("bmr_pieces_count", "ALTER TABLE speed_bucket_history ADD COLUMN bmr_pieces_count INTEGER NOT NULL DEFAULT 0"),
            ("lug_fill_percent", "ALTER TABLE speed_bucket_history ADD COLUMN lug_fill_percent REAL NOT NULL DEFAULT 0"),
            ("mongo_pieces_count", "ALTER TABLE speed_bucket_history ADD COLUMN mongo_pieces_count INTEGER NOT NULL DEFAULT 0"),
            ("top_product_id", "ALTER TABLE speed_bucket_history ADD COLUMN top_product_id TEXT"),
            ("top_product_name", "ALTER TABLE speed_bucket_history ADD COLUMN top_product_name TEXT"),
            ("shift_instance_id", "ALTER TABLE speed_bucket_history ADD COLUMN shift_instance_id INTEGER"),
            ("production_program_id", "ALTER TABLE speed_bucket_history ADD COLUMN production_program_id INTEGER"),
        ]
        
        for col_name, sql in migrations:
            if col_name not in columns:
                conn.execute(sql)
        conn.commit()

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lug_counter_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                captured_at TEXT NOT NULL,
                shift_date TEXT,
                shift_name TEXT,
                source TEXT,
                plc_ip TEXT,
                bmw_total INTEGER NOT NULL DEFAULT 0,
                bmr_total INTEGER NOT NULL DEFAULT 0,
                loader_operational INTEGER,
                speed_set_lpm REAL,
                payload_json TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_lug_counter_ts ON lug_counter_snapshots(captured_at)"
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS speed_shift_product_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shift_signature TEXT NOT NULL,
                shift_date TEXT,
                shift_name TEXT,
                product_id TEXT,
                product_name TEXT,
                pieces_count INTEGER NOT NULL DEFAULT 0,
                share_percent REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_speed_product_sig ON speed_shift_product_history(shift_signature)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_speed_bucket_sig ON speed_bucket_history(shift_signature, bucket_minutes)"
        )
        conn.commit()
    except Exception as e:
        db_logger.error(f"SQLite speed history table init failed: {e}", exc_info=True)
    finally:
        conn.close()

@contextmanager
def get_sqlite_conn():
    """Context manager to yield a SQLite connection and guarantee closure."""
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()

def init_mes_tables() -> None:
    from datetime import datetime
    db_logger.info("Initializing SQLite MES/MOM tables if needed")
    conn = sqlite3.connect(INDICADORES_HISTORY_DB_FILE)
    try:
        # Create schema_version control
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        
        # Check if version 1 already applied
        row = conn.execute("SELECT version FROM schema_version WHERE version = 1").fetchone()
        if not row:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shift_instances (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL,
                    inicio TEXT NOT NULL,
                    termino TEXT NOT NULL,
                    colacion TEXT NOT NULL,
                    supervisor TEXT,
                    operador TEXT,
                    line_fill_green_percent REAL DEFAULT 95.0,
                    line_fill_amber_percent REAL DEFAULT 80.0,
                    status TEXT NOT NULL, -- DRAFT, ACTIVE, CLOSED, ARCHIVED
                    start_time TEXT, -- ISO timestamp
                    end_time TEXT, -- ISO timestamp
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    shift_signature TEXT UNIQUE,
                    jornada TEXT,
                    observaciones_inicio TEXT,
                    observaciones_cierre TEXT
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS production_programs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    shift_instance_id INTEGER NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    machine_shares_json TEXT, -- json config string
                    status TEXT NOT NULL, -- EMPTY, DRAFT, ACTIVE, CLOSED
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS production_program_segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    program_id INTEGER NOT NULL,
                    nombre TEXT NOT NULL,
                    inicio TEXT NOT NULL,
                    termino TEXT NOT NULL,
                    escuadria_cepilladora TEXT NOT NULL,
                    escuadria_sorter TEXT NOT NULL,
                    activo INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
                """
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS shift_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    shift_instance_id INTEGER,
                    event_type TEXT NOT NULL, -- START, CLOSE, UPDATE_PROGRAM, etc.
                    description TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            
            # Record version 1 application
            conn.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (1, ?)",
                (datetime.now().isoformat(),)
            )
            
        # Safe migration for shift_instances to add new columns if they do not exist
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(shift_instances)")
        columns = [col[1] for col in cursor.fetchall()]
        if "jornada" not in columns:
            conn.execute("ALTER TABLE shift_instances ADD COLUMN jornada TEXT")
        if "observaciones_inicio" not in columns:
            conn.execute("ALTER TABLE shift_instances ADD COLUMN observaciones_inicio TEXT")
        if "observaciones_cierre" not in columns:
            conn.execute("ALTER TABLE shift_instances ADD COLUMN observaciones_cierre TEXT")

        conn.commit()
    except Exception as e:
        db_logger.error(f"SQLite MES tables init failed: {e}", exc_info=True)
    finally:
        conn.close()

# Initialize databases on import
init_indicadores_history_db()
init_speed_history_db()
init_mes_tables()
