from __future__ import annotations

import ast
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH

ROOT = Path(r"e:\Drymill_2.0")
BACKEND_MAIN = ROOT / "src" / "backend" / "main.py"
FRONTEND_DIR = ROOT / "src" / "frontend"
SCRIPTS_DIR = ROOT / "scripts"
REPORT_PATH = ROOT / "docs" / "Informe_Arquitectura_DryMill_2_0.docx"


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1", errors="ignore")


def get_top_structure() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for d in [
        ROOT,
        ROOT / "src",
        ROOT / "src" / "backend",
        ROOT / "src" / "frontend",
        ROOT / "scripts",
        ROOT / "data",
        ROOT / "data" / "offline_data",
        ROOT / "portable_v0",
    ]:
        if d.exists():
            out[str(d.relative_to(ROOT)) if d != ROOT else "."] = sorted([p.name + ("/" if p.is_dir() else "") for p in d.iterdir()])
    return out


def parse_function_docs(py_text: str) -> dict[str, str]:
    docs: dict[str, str] = {}
    tree = ast.parse(py_text)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            d = ast.get_docstring(node)
            if d:
                docs[node.name] = d.strip().splitlines()[0].strip()
    return docs


def parse_endpoints(py_text: str) -> list[dict[str, str]]:
    endpoint_re = re.compile(r"^@app\.(get|post|put|delete|patch|websocket)\(\"([^\"]+)\"\)")
    def_re = re.compile(r"^(async\s+def|def)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\((.*)\)\s*:")

    lines = py_text.splitlines()
    docs = parse_function_docs(py_text)
    endpoints: list[dict[str, str]] = []

    i = 0
    while i < len(lines):
        m = endpoint_re.match(lines[i].strip())
        if not m:
            i += 1
            continue
        method = m.group(1).upper()
        route = m.group(2)
        line_no = i + 1

        j = i + 1
        fn = ""
        params = ""
        while j < len(lines):
            d = def_re.match(lines[j].strip())
            if d:
                fn = d.group(2)
                params = d.group(3).strip()
                break
            if lines[j].strip().startswith("@app."):
                break
            j += 1

        desc = docs.get(fn, "Sin docstring explicito")
        param_names = []
        if params:
            raw_parts = [p.strip() for p in params.split(",") if p.strip()]
            for p in raw_parts:
                p = p.split(":", 1)[0].split("=", 1)[0].strip()
                if p and p not in {"request", "websocket"}:
                    param_names.append(p)
        params_txt = ", ".join(param_names) if param_names else "Sin parametros explicitos"

        if method == "GET":
            response_txt = "JSON (datos o status/error)"
            example = f"GET {route}"
        elif method == "WEBSOCKET":
            response_txt = "Mensajes websocket en tiempo real"
            example = f"WS {route}"
        else:
            response_txt = "JSON (status/error y/o payload resultante)"
            example = f"{method} {route}"

        endpoints.append(
            {
                "method": method,
                "route": route,
                "function": fn or "No detectada",
                "line": str(line_no),
                "description": desc,
                "params": params_txt,
                "response": response_txt,
                "example": example,
                "module": f"src/backend/main.py:{line_no}",
            }
        )
        i = j + 1

    return endpoints


def frontend_route_usage(endpoints: list[dict[str, str]]) -> dict[str, list[str]]:
    html_files = sorted(FRONTEND_DIR.glob("*.html"))
    content = {f.name: read_text(f) for f in html_files}
    usage: dict[str, list[str]] = {}
    for ep in endpoints:
        route = ep["route"]
        hits = []
        for name, text in content.items():
            if route in text:
                hits.append(name)
        usage[route] = hits
    return usage


def parse_sqlite_tables(py_text: str) -> dict[str, list[str]]:
    tables: dict[str, list[str]] = {}
    for m in re.finditer(r"CREATE TABLE IF NOT EXISTS\s+([a-zA-Z0-9_]+)\s*\((.*?)\)\s*\"\"\"", py_text, re.S):
        table = m.group(1)
        body = m.group(2)
        cols = []
        for line in body.splitlines():
            t = line.strip().rstrip(",")
            if not t:
                continue
            col = t.split()[0]
            if col.upper() in {"PRIMARY", "FOREIGN", "UNIQUE", "CHECK"}:
                continue
            cols.append(col)
        tables[table] = cols
    return tables


def parse_mongo_collections(py_text: str) -> list[str]:
    cols = sorted(set(re.findall(r"db\.([a-zA-Z_][a-zA-Z0-9_]*)\.", py_text)))
    return cols


def parse_dependencies() -> dict[str, list[str]]:
    deps: dict[str, list[str]] = {}
    req = ROOT / "portable_v0" / "requirements_portable.txt"
    deps["requirements_portable.txt"] = [ln.strip() for ln in read_text(req).splitlines() if ln.strip()] if req.exists() else []

    main_text = read_text(BACKEND_MAIN)
    imports = []
    for ln in main_text.splitlines()[:120]:
        s = ln.strip()
        if s.startswith("import ") or s.startswith("from "):
            imports.append(s)
    deps["main_imports"] = imports
    return deps


def detect_industrial_features(py_text: str) -> dict[str, str]:
    features: dict[str, str] = {}
    features["STOMP"] = "Detectado (stomp.py, topics board.new/piece.new, raw counter bridge)" if "stomp" in py_text else "No detectado"
    features["MongoDB"] = "Detectado (pymongo MongoClient hacia TISA_HOST)" if "MongoClient" in py_text else "No detectado"
    features["Simulacion_offline"] = "Detectado (/api/sim/offline/* y scripts/simulate_offline_line.py)" if "/api/sim/offline" in py_text else "No detectado"
    features["PLC_directo_pylogix"] = "No detectado en el analisis del codigo" if "pylogix" not in py_text and "pycomm3" not in py_text else "Detectado"
    features["Velocidad_intervalos"] = "Detectado (/api/speed/shift-series buckets 1,10,30,60)" if "VALID = {1, 10, 30, 60}" in py_text or "VALID_BUCKETS = {1, 10, 30, 60}" in py_text else "No detectado"
    features["Turnos_y_programas"] = "Detectado (/api/config/shift, /api/config/consumo-programa, /api/turnos/tabla)"
    return features


def add_paragraphs(doc: Document, lines: list[str]) -> None:
    for ln in lines:
        doc.add_paragraph(ln)


def main() -> None:
    py_text = read_text(BACKEND_MAIN)
    endpoints = parse_endpoints(py_text)
    usage = frontend_route_usage(endpoints)
    sqlite_tables = parse_sqlite_tables(py_text)
    mongo_cols = parse_mongo_collections(py_text)
    deps = parse_dependencies()
    features = detect_industrial_features(py_text)
    structure = get_top_structure()

    today = datetime.now().strftime("%d-%m-%Y")

    doc = Document()

    # Portada
    p = doc.add_paragraph("Informe Tecnico de Arquitectura - Proyecto DryMill 2.0")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].bold = True
    p.runs[0].font.size = doc.styles["Title"].font.size

    p2 = doc.add_paragraph(f"Autor: Victor Valenzuela\nFecha: {today}\nVersion: 1.0")
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_page_break()

    # Indice manual
    doc.add_heading("Indice", level=1)
    index_items = [
        "1. Introduccion",
        "2. Objetivo del informe",
        "3. Alcance del analisis",
        "4. Descripcion general del proyecto",
        "5. Estructura de carpetas",
        "6. Arquitectura general del sistema",
        "7. Componentes principales",
        "8. Backend",
        "9. APIs disponibles",
        "10. Frontend",
        "11. Persistencia y base de datos",
        "12. Configuracion del sistema",
        "13. Integracion industrial / PLC / simulacion",
        "14. Flujo de datos",
        "15. Flujo operativo del sistema",
        "16. Dependencias",
        "17. Seguridad y manejo de errores",
        "18. Fortalezas detectadas",
        "19. Riesgos y oportunidades de mejora",
        "20. Recomendaciones tecnicas",
        "21. Conclusion",
        "22. Anexos",
    ]
    add_paragraphs(doc, index_items)

    # 1
    doc.add_heading("1. Introduccion", level=1)
    add_paragraphs(doc, [
        "Este informe documenta la arquitectura real del proyecto DryMill 2.0 a partir del analisis del codigo fuente existente.",
        "El sistema corresponde a una plataforma operativa industrial para monitoreo, analitica de turno, velocidad de linea y reporteria.",
    ])

    # 2
    doc.add_heading("2. Objetivo del informe", level=1)
    add_paragraphs(doc, [
        "Documentar de forma integral la arquitectura, componentes, APIs, persistencia, integraciones industriales y flujo operativo.",
        "Identificar fortalezas, riesgos y recomendaciones concretas para evolucion tecnica del sistema.",
    ])

    # 3
    doc.add_heading("3. Alcance del analisis", level=1)
    add_paragraphs(doc, [
        "Se analizaron backend Python/FastAPI, frontend HTML/JS, scripts operativos y diagnostico, configuraciones JSON, SQLite local, y puntos de integracion con TISA (MongoDB + STOMP).",
        "No se detecto implementacion de escritura directa a PLC mediante pylogix/pycomm3 en este repositorio.",
    ])

    # 4
    doc.add_heading("4. Descripcion general del proyecto", level=1)
    add_paragraphs(doc, [
        "DryMill 2.0 centraliza la operacion de turnos, indicadores en linea, velocidad real vs potencial, analisis de buzones y reporteria.",
        "El backend sirve APIs y archivos frontend estaticos, consulta datos productivos desde MongoDB TISA y eventos STOMP, y persiste historicos locales en SQLite.",
    ])

    # 5
    doc.add_heading("5. Estructura de carpetas", level=1)
    for k, values in structure.items():
        doc.add_paragraph(f"{k}", style="List Bullet")
        shown = values[:30]
        for v in shown:
            doc.add_paragraph(f"- {v}")
        if len(values) > len(shown):
            doc.add_paragraph(f"- ... ({len(values)-len(shown)} elementos adicionales)")

    # 6
    doc.add_heading("6. Arquitectura general del sistema", level=1)
    add_paragraphs(doc, [
        "Diagrama textual de arquitectura:",
        "Sensores/Linea -> TISA (MongoDB + STOMP) -> Backend FastAPI (src/backend/main.py) -> APIs REST + WebSocket -> Frontend HTML/JS (src/frontend) -> Operacion de turno/reportes.",
        "Persistencia local complementaria: SQLite (indicadores_turnos.sqlite3) + JSON de configuracion (turno, personal, presets, modelo KPI, consumo).",
    ])

    # 7
    doc.add_heading("7. Componentes principales", level=1)
    comp_table = doc.add_table(rows=1, cols=3)
    comp_table.style = "Table Grid"
    hdr = comp_table.rows[0].cells
    hdr[0].text = "Componente"
    hdr[1].text = "Archivo(s)"
    hdr[2].text = "Responsabilidad"
    components = [
        ("Backend API", "src/backend/main.py", "Orquestacion, KPIs, reportes, turnos, velocidad, websocket"),
        ("Motor reportes", "src/backend/data_engine.py", "Extraccion/transformacion y reportes auxiliares"),
        ("UI Turnos", "src/frontend/turnos_tablero.html", "Vista consolidada de turnos, indicadores y programa"),
        ("UI Velocidad", "src/frontend/velocidad_turno.html", "Series de velocidad por buckets"),
        ("UI Buzones", "src/frontend/live_buzones.html", "Estado en vivo de bins y paquetes"),
        ("Scripts industrial", "scripts/*.py", "Diagnostico STOMP/Mongo, simulacion offline, monitoreo"),
    ]
    for a, b, c in components:
        r = comp_table.add_row().cells
        r[0].text = a
        r[1].text = b
        r[2].text = c

    # 8
    doc.add_heading("8. Backend", level=1)
    add_paragraphs(doc, [
        "Framework detectado: FastAPI con Uvicorn.",
        "Archivo principal de arranque: src/backend/main.py (monta frontend via StaticFiles y expone APIs).",
        "Servicios principales: stats diarios, turnos, consumo programa, velocidad por bucket, reportes, buzones live, simulacion offline, websocket /ws/live.",
        "Hilos de background: run_db_poll_bridge (poll Mongo) y run_raw_piece_counter_bridge (STOMP).",
        "Manejo de errores: respuestas JSONResponse con codigos HTTP, cache de respaldo en /api/stats/today, conmutacion a DEMO_MODE y circuito de recuperacion DB.",
    ])

    # 9
    doc.add_heading("9. APIs disponibles", level=1)
    doc.add_paragraph(f"Cantidad total de endpoints detectados en src/backend/main.py: {len(endpoints)}")
    api_table = doc.add_table(rows=1, cols=8)
    api_table.style = "Table Grid"
    h = api_table.rows[0].cells
    h[0].text = "Metodo"
    h[1].text = "Ruta"
    h[2].text = "Descripcion"
    h[3].text = "Parametros"
    h[4].text = "Respuesta esperada"
    h[5].text = "Modulo/archivo"
    h[6].text = "Ejemplo"
    h[7].text = "Relacion frontend/servicios"

    for ep in endpoints:
        row = api_table.add_row().cells
        route = ep["route"]
        used = usage.get(route, [])
        relation = ", ".join(used[:3]) if used else "Uso frontend no detectado explicito"
        row[0].text = ep["method"]
        row[1].text = route
        row[2].text = ep["description"]
        row[3].text = ep["params"]
        row[4].text = ep["response"]
        row[5].text = ep["module"]
        row[6].text = ep["example"]
        row[7].text = relation

    # 10
    doc.add_heading("10. Frontend", level=1)
    htmls = sorted([p.name for p in FRONTEND_DIR.glob("*.html")])
    add_paragraphs(doc, [
        "Tecnologia: HTML + CSS + JavaScript vanilla, con librerias vendor (Chart.js, Bootstrap/jQuery en vistas especificas).",
        "Las vistas consumen APIs REST con fetch y en algunos casos websocket para actualizacion en linea.",
        "Vistas detectadas:",
    ])
    for name in htmls:
        doc.add_paragraph(name, style="List Bullet")
    add_paragraphs(doc, [
        "Paneles y dashboards principales: turnos_tablero, indicadores_en_linea, velocidad_turno, live_buzones, brechas_alimentacion, reports.",
        "Mejoras UX recomendadas: unificar componentes de estado/error, normalizar navegación, estandarizar cards KPI y skeleton loaders.",
    ])

    # 11
    doc.add_heading("11. Persistencia y base de datos", level=1)
    add_paragraphs(doc, [
        "Persistencia detectada:",
        "- MongoDB TISA (colecciones operativas de produccion).",
        "- SQLite local (indicadores_turnos.sqlite3).",
        "- JSON local para configuracion y catalogos offline.",
        "Colecciones Mongo detectadas en codigo:",
        ", ".join(mongo_cols),
        "Tablas SQLite detectadas:",
    ])
    for t, cols in sqlite_tables.items():
        doc.add_paragraph(f"Tabla {t}: {', '.join(cols)}")

    # 12
    doc.add_heading("12. Configuracion del sistema", level=1)
    add_paragraphs(doc, [
        "Archivos de configuracion en raiz: shift_config.json, staff_config.json, shift_presets.json, kpi_model.json, consumo_programa.json, fo_restricciones_config.json.",
        "Variables de entorno relevantes: TISA_HOST, MONGO_PORT, MONGO_TIMEOUT_MS, STOMP_PORT, RAW_COUNTER_TOPICS, API_HOST, API_PORT.",
        "Script de inicio operativo: iniciar_drymill.bat.",
    ])

    # 13
    doc.add_heading("13. Integracion industrial / PLC / simulacion", level=1)
    for k, v in features.items():
        doc.add_paragraph(f"{k}: {v}")
    add_paragraphs(doc, [
        "Calculo velocidad real vs potencial: implementado en compute_speed_buckets_for_shift y expuesto en /api/speed/shift-series.",
        "Turnos y programas de produccion: gestion via /api/config/shift y /api/config/consumo-programa.",
        "Eventos/alertas: soporte de eventos STOMP y websocket para clientes activos.",
    ])

    # 14
    doc.add_heading("14. Flujo de datos", level=1)
    add_paragraphs(doc, [
        "1) Ingesta: eventos STOMP y documentos Mongo (datalogger_products, bin_statuses, dead_times).",
        "2) Procesamiento: funciones de KPIs de turno, velocidad, brechas de alimentacion, mezclas por escuadria.",
        "3) Persistencia local: archivado en SQLite para historico de indicadores y buckets de velocidad.",
        "4) Exposicion: APIs REST + websocket /ws/live.",
        "5) Visualizacion: vistas HTML consumen endpoints para dashboards y tablas.",
    ])

    # 15
    doc.add_heading("15. Flujo operativo del sistema", level=1)
    add_paragraphs(doc, [
        "Paso 1: Arranque backend (python src/backend/main.py).",
        "Paso 2: Carga de catalogos y mapeos de sensores en startup_event.",
        "Paso 3: Inicio de bridges en hilos (poll DB y raw counter STOMP).",
        "Paso 4: Operador define/activa turno y programa de consumo.",
        "Paso 5: Durante turno, frontend consulta /api/stats/today y /api/speed/shift-series para seguimiento operativo.",
        "Paso 6: Cierre/archivo de turno mediante endpoints de historico.",
    ])

    # 16
    doc.add_heading("16. Dependencias", level=1)
    add_paragraphs(doc, ["Dependencias declaradas en portable_v0/requirements_portable.txt:"])
    for d in deps.get("requirements_portable.txt", []):
        doc.add_paragraph(d, style="List Bullet")
    add_paragraphs(doc, [
        "No se detectaron archivos pyproject.toml/setup.py/requirements global en la raiz del repositorio.",
    ])

    # 17
    doc.add_heading("17. Seguridad y manejo de errores", level=1)
    add_paragraphs(doc, [
        "No se detecta autenticacion/autorizacion en endpoints (API abierta en red local).",
        "Manejo de errores principalmente por try/except y JSONResponse(status_code=4xx/5xx).",
        "Existe control de degradacion por caida de Mongo (DEMO_MODE) y cache temporal para aliviar carga.",
        "Recomendable incorporar control de acceso por rol, CORS endurecido y validacion de payload mas estricta.",
    ])

    # 18
    doc.add_heading("18. Fortalezas detectadas", level=1)
    strengths = [
        "Cobertura funcional amplia para operacion industrial (turnos, velocidad, bins, reportes, simulacion).",
        "Integracion dual de datos (Mongo + STOMP) con mecanismos de continuidad.",
        "Persistencia historica local en SQLite para trazabilidad.",
        "Endpoints especializados para analisis por turno y velocidad por intervalos 1/10/30/60 minutos.",
        "Scripts de diagnostico utiles para soporte en planta y pruebas offline.",
    ]
    for s in strengths:
        doc.add_paragraph(s, style="List Bullet")

    # 19
    doc.add_heading("19. Riesgos y oportunidades de mejora", level=1)
    risks = [
        "Archivo monolitico src/backend/main.py con alta densidad de responsabilidades.",
        "Ausencia de capa de autenticacion en APIs operativas.",
        "Dependencia fuerte de disponibilidad de TISA_HOST (Mongo/STOMP).",
        "Uso intensivo de logica en frontend HTML sin framework modular puede dificultar mantenibilidad.",
        "Versionado de configuraciones y migraciones de datos no formalizado.",
    ]
    for r in risks:
        doc.add_paragraph(r, style="List Bullet")

    # 20
    doc.add_heading("20. Recomendaciones tecnicas", level=1)
    recs = [
        "Refactorizar backend en modulos: routers, services, repositories, domain.",
        "Separar capa de integracion industrial (STOMP/Mongo) en servicios desacoplados con colas internas.",
        "Agregar autenticacion (token/API key local) y control de permisos por vista/endpoint.",
        "Unificar validacion de entrada con modelos Pydantic para todos los POST.",
        "Mejorar observabilidad: logging estructurado, correlacion de request, metricas Prometheus opcionales.",
        "Incorporar pruebas automatizadas de endpoints criticos y regresion de calculo de velocidad.",
        "Documentar contratos API en OpenAPI extendido con ejemplos y errores esperados.",
        "Mantener velocidad por intervalos 1/10/30/60 como contrato estable y agregar comparativos de tendencia.",
    ]
    for r in recs:
        doc.add_paragraph(r, style="List Bullet")

    # 21
    doc.add_heading("21. Conclusion", level=1)
    add_paragraphs(doc, [
        "DryMill 2.0 presenta una base funcional robusta para operacion en planta, con capacidades de monitoreo y analitica relevantes.",
        "La principal linea de evolucion recomendada es la modularizacion del backend y el endurecimiento de seguridad, manteniendo la continuidad operativa local.",
    ])

    # 22
    doc.add_heading("22. Anexos", level=1)
    add_paragraphs(doc, [
        "Anexo A: Lista completa de endpoints incluida en la seccion 9.",
        "Anexo B: Archivos de configuracion detectados en la raiz del proyecto.",
        "Anexo C: Scripts operativos y de diagnostico en carpeta scripts/.",
        "Anexo D: Nota de PLC directo: No detectado en el analisis del codigo para escritura directa de tags desde backend Python.",
    ])

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(REPORT_PATH)
    print(str(REPORT_PATH))
    print(f"endpoints_detectados={len(endpoints)}")


if __name__ == "__main__":
    main()
