"""
Genera el informe de sensores y fuentes de datos DryMill en formato .docx
Ejecutar: python scripts/generar_informe_sensores.py
"""
from docx import Document
from docx.shared import Pt, RGBColor, Cm, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from datetime import datetime
import os

OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "Informe_Sensores_DryMill.docx")

# ── Colores corporativos ──────────────────────────────────────────────────────
COLOR_NARANJA  = RGBColor(0xE6, 0x5C, 0x00)   # encabezados principales
COLOR_GRIS_OSC = RGBColor(0x40, 0x40, 0x40)   # texto cuerpo
COLOR_GRIS_CLR = RGBColor(0xF2, 0xF2, 0xF2)   # fondo fila impar
COLOR_NARANJA_CLR = RGBColor(0xFF, 0xE0, 0xCC) # fondo header tabla
COLOR_BLANCO   = RGBColor(0xFF, 0xFF, 0xFF)
COLOR_VERDE    = RGBColor(0x1A, 0x7A, 0x3C)
COLOR_AZUL     = RGBColor(0x1A, 0x5C, 0x9A)
COLOR_AMARILLO = RGBColor(0x99, 0x6B, 0x00)

def set_cell_bg(cell, rgb: RGBColor):
    tc   = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd  = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), f"{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}")
    tcPr.append(shd)

def set_cell_border(cell, **borders):
    tc   = cell._tc
    tcPr = tc.get_or_add_tcPr()
    tcBorders = OxmlElement('w:tcBorders')
    for side, color in borders.items():
        el = OxmlElement(f'w:{side}')
        el.set(qn('w:val'), 'single')
        el.set(qn('w:sz'), '4')
        el.set(qn('w:color'), color)
        tcBorders.append(el)
    tcPr.append(tcBorders)

def heading1(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after  = Pt(4)
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(14)
    run.font.color.rgb = COLOR_NARANJA
    # Línea inferior naranja
    pPr = p._p.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom')
    bottom.set(qn('w:val'), 'single')
    bottom.set(qn('w:sz'), '6')
    bottom.set(qn('w:color'), 'E65C00')
    pBdr.append(bottom)
    pPr.append(pBdr)
    return p

def heading2(doc, text, color=COLOR_GRIS_OSC):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after  = Pt(2)
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(11)
    run.font.color.rgb = color
    return p

def body(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after  = Pt(4)
    run = p.add_run(text)
    run.font.size = Pt(10)
    run.font.color.rgb = COLOR_GRIS_OSC
    return p

def add_table(doc, headers, rows, col_widths=None):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.style = 'Table Grid'

    # Header row
    hrow = table.rows[0]
    for i, h in enumerate(headers):
        cell = hrow.cells[i]
        set_cell_bg(cell, COLOR_NARANJA_CLR)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(h)
        run.bold = True
        run.font.size = Pt(9)
        run.font.color.rgb = COLOR_NARANJA
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER

    # Data rows
    for ri, row_data in enumerate(rows):
        row = table.rows[ri + 1]
        bg = COLOR_GRIS_CLR if ri % 2 == 0 else COLOR_BLANCO
        for ci, val in enumerate(row_data):
            cell = row.cells[ci]
            set_cell_bg(cell, bg)
            p = cell.paragraphs[0]
            run = p.add_run(str(val))
            run.font.size = Pt(9)
            run.font.color.rgb = COLOR_GRIS_OSC
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER

    # Ancho de columnas
    if col_widths:
        for i, width in enumerate(col_widths):
            for row in table.rows:
                row.cells[i].width = Cm(width)

    doc.add_paragraph()  # espacio post-tabla
    return table


def build_document():
    doc = Document()

    # ── Márgenes ──
    for section in doc.sections:
        section.top_margin    = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin   = Cm(2.8)
        section.right_margin  = Cm(2.8)

    # ── Portada ──────────────────────────────────────────────────────────────
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(40)
    r = p.add_run("DRYMILL 2.0")
    r.bold = True
    r.font.size = Pt(28)
    r.font.color.rgb = COLOR_NARANJA

    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = p2.add_run("Inventario de Sensores y Fuentes de Datos")
    r2.bold = True
    r2.font.size = Pt(16)
    r2.font.color.rgb = COLOR_GRIS_OSC

    p3 = doc.add_paragraph()
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r3 = p3.add_run(f"Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    r3.font.size = Pt(10)
    r3.font.color.rgb = RGBColor(0x88, 0x88, 0x88)
    p3.paragraph_format.space_after = Pt(30)

    doc.add_page_break()

    # ── 1. SENSORES FÍSICOS DE PIEZA ──────────────────────────────────────────
    heading1(doc, "1. Sensores Físicos de Pieza — Medición en Línea")
    body(doc, (
        "Cada pieza que pasa por la línea genera un documento en la colección MongoDB "
        "datalogger_products y se emite en tiempo real por el topic STOMP "
        "/exchange/model/datalogger_product.<id>.create. "
        "El subdocumento 'sensors' contiene las mediciones directas de los sensores ópticos/láser instalados."
    ))

    heading2(doc, "1.1  Sensores dimensionales y de clasificación", COLOR_NARANJA)
    add_table(doc,
        ["Campo MongoDB", "Unidad / Tipo", "Descripción"],
        [
            ["sensors.thickness_sensor.value",  "mm (entero)",    "Espesor real medido por sensor óptico láser"],
            ["sensors.width_sensor.value",       "mm (entero)",    "Ancho real medido por sensor óptico láser"],
            ["sensors.length_sensor.value",      "mm (float)",     "Largo medido por encoder de cadena + fotocélula"],
            ["sensors.humidity_sensor.mark_id",  "entero 0–N",     "Marca de humedad; decodificada con tabla humidities del sensor_config"],
            ["sensors.moisture_sensor.mark_id",  "entero 0–N",     "Alias alternativo del sensor de humedad (según versión firmware)"],
            ["sensors.grading_sensor.mark_id",   "entero 0–14",    "Grado asignado por el clasificador óptico: 0=x (rechazo), 1–14 grados comerciales"],
            ["sensors.edge_near_sensor.value",   "mm",             "Distancia del borde cercano (lado operador) desde referencia mecánica"],
            ["sensors.edge_far_sensor.value",    "mm",             "Distancia del borde lejano (lado motor) desde referencia mecánica"],
            ["sensors.edge_sensor.value",        "mm",             "Borde unificado (presente en registros históricos anteriores a separación near/far)"],
        ],
        col_widths=[6.5, 3.0, 8.5]
    )

    body(doc, (
        "NOTA — Los mark_id del sensor de bordes son una codificación binaria: "
        "mark_id = near_mm_code + far_mm_code × 256. "
        "La tabla 'edges' en sensor_config.json contiene la decodificación completa con valores near/far en mm "
        "para cada combinación posible (más de 25 combinaciones disponibles en la línea actual)."
    ))

    heading2(doc, "1.2  Campos de decisión lógica por pieza (nivel raíz del documento)", COLOR_NARANJA)
    add_table(doc,
        ["Campo", "Tipo", "Descripción"],
        [
            ["lug_id",           "entero",      "Posición en la cadena transportadora (lugloader). Permite rastrear físicamente la madera."],
            ["fence_pos",        "float mm",    "Posición de la reja/fence en el instante de clasificación"],
            ["measured_length",  "float mm",    "Largo real medido (redundante con length_sensor.value para compatibilidad)"],
            ["bin_id",           "entero 1–33", "Buzón de destino asignado por el clasificador (33 buzones disponibles)"],
            ["package_id",       "entero",      "ID del paquete activo en ese buzón al momento de clasificar la pieza"],
            ["reject",           "bool",        "True si la pieza fue rechazada (no entra en ningún buzón)"],
            ["stop",             "bool",        "True si la pieza causó una parada de línea"],
            ["slash",            "bool",        "True si la pieza fue enviada a recorte (slash)"],
            ["evacuate",         "bool",        "True si esta pieza disparó la evacuación automática del paquete"],
            ["reason",           "string",      "Razón textual de rechazo / parada / slash (e.g. 'WIDTH_OUT', 'MANUAL_STOP')"],
            ["product.max_line_speed", "float lpm", "Velocidad máxima de línea configurada para el producto activo"],
            ["package_size.width",     "mm",    "Ancho físico del paquete configurado para ese buzón"],
            ["package_size.layers",    "entero", "Número de capas del paquete configurado"],
            ["package_size.separator_frequency", "entero", "Cada cuántas capas se inserta un separador"],
        ],
        col_widths=[5.5, 3.0, 9.5]
    )

    # ── 2. EVENTOS DE LÍNEA ───────────────────────────────────────────────────
    heading1(doc, "2. Eventos de Línea — MongoDB collection: line_infos")
    body(doc, (
        "Registra todos los eventos de parada de línea con timestamp y tipo. "
        "No existe campo stop_end en la colección: la duración del paro se infiere "
        "comparando el timestamp del evento con la siguiente pieza producida."
    ))
    add_table(doc,
        ["Campo", "Valor", "Descripción"],
        [
            ["type", "1", "Falla automática (fault) — disparada por el PLC o sistema de control"],
            ["type", "2", "Paro manual del operador — registrado desde interfaz o botón físico"],
            ["created_at", "ISODate", "Timestamp UTC del inicio del evento"],
            ["_id", "ObjectId", "Identificador único del evento"],
        ],
        col_widths=[4.0, 3.0, 11.0]
    )

    # ── 3. PAQUETES EVACUADOS ─────────────────────────────────────────────────
    heading1(doc, "3. Paquetes Evacuados — MongoDB collection: datalogger_packages")
    body(doc, (
        "Cada paquete descargado o evacuado queda registrado con su composición completa. "
        "Esta colección es la fuente primaria para el KPI de Stacker 1 "
        "(capas efectivas vs capas objetivo) y para el análisis de productividad por programa."
    ))
    add_table(doc,
        ["Campo", "Tipo", "Descripción"],
        [
            ["bin_id",                    "entero",  "Buzón del cual fue evacuado el paquete"],
            ["product",                   "objeto",  "Producto del paquete: nombre, escuadría, humedad, grado"],
            ["package_size.layers",       "entero",  "Capas configuradas para el paquete"],
            ["package_size.product_quantity", "entero", "Piezas totales configuradas para el paquete"],
            ["created_at",               "ISODate", "Timestamp de evacuación"],
        ],
        col_widths=[5.0, 3.0, 10.0]
    )

    # ── 4. ESTADO DE BUZONES ──────────────────────────────────────────────────
    heading1(doc, "4. Estado de Buzones — MongoDB: bin_status + STOMP en tiempo real")
    add_table(doc,
        ["Fuente", "Campo / Topic", "Dato disponible"],
        [
            ["MongoDB bin_status",   "status",   "Estado: active / full / spare"],
            ["MongoDB bin_status",   "enabled",  "Si el buzón está habilitado para recibir madera"],
            ["MongoDB bin_status",   "bin_id",   "Número de buzón (0–33)"],
            ["STOMP en tiempo real", "/exchange/model/bin_status.<id>.update", "Notificación de cambio de estado instantáneo vía broker"],
        ],
        col_widths=[4.5, 7.0, 6.5]
    )

    # ── 5. STREAMING STOMP ────────────────────────────────────────────────────
    heading1(doc, "5. Streaming en Tiempo Real — Broker STOMP 192.168.22.10:61613")
    body(doc, (
        "El broker ActiveMQ expone múltiples topics accesibles con las credenciales del sistema. "
        "La suscripción wildcard /exchange/model/# captura todos los eventos del intercambio. "
        "Los topics identificados son:"
    ))
    add_table(doc,
        ["Topic / Destino", "Evento / Contenido"],
        [
            ["/exchange/model/#",                                  "Wildcard — captura todos los eventos del exchange model"],
            ["/exchange/model/datalogger_product.<id>.create",     "Nueva pieza procesada, incluye todos los sensores"],
            ["/exchange/model/bin_status.<id>.update",             "Cambio de estado de un buzón específico"],
            ["/exchange/model/board.new",                          "Nuevo tablero/board ingresado a la línea"],
            ["/exchange/model/piece.new",                          "Pieza nueva (canal alternativo)"],
            ["/topic/pieces",                                      "Canal de piezas (protocolo legado)"],
            ["/topic/dry_mill.pieces",                             "Canal de piezas DryMill (protocolo actual)"],
            ["/topic/online_products",                             "Productos activos en línea en tiempo real"],
            ["/topic/boards",                                      "Canal de tableros (detectado en discovery)"],
        ],
        col_widths=[8.0, 10.0]
    )
    body(doc, (
        "NOTA — Un script de captura ejecutado durante un turno completo "
        "(/exchange/model/#) puede revelar topics adicionales no documentados "
        "(sorter, trimmer, stacker, sierra) que el broker emite durante la operación."
    ))

    # ── 6. CATÁLOGOS MONGODB ──────────────────────────────────────────────────
    heading1(doc, "6. Catálogos y Configuración — MongoDB")
    add_table(doc,
        ["Colección", "Contenido principal"],
        [
            ["products",      "Catálogo de productos: nombre, escuadría nominal, límites de humedad, grado, velocidad máxima de línea"],
            ["sorts",         "Clasificaciones configuradas en el sistema"],
            ["sensor_config", "Tablas de decodificación: grades (mark_id 0–14 → nombre), humidities, edges (near/far mm por mark_id)"],
            ["bin_status",    "Estado operativo actual de los 34 buzones (bin_id 0–33)"],
        ],
        col_widths=[4.0, 14.0]
    )

    # ── 7. DATOS LOCALES DEL SISTEMA ──────────────────────────────────────────
    heading1(doc, "7. Datos y Configuración Local del Sistema (sin dependencia de red)")
    add_table(doc,
        ["Archivo", "Contenido / Dato disponible"],
        [
            ["shift_config.json",             "Turno activo: hora inicio, hora colación, nombre supervisor y operador"],
            ["staff_config.json",             "Listado de personal disponible para asignación a turnos"],
            ["kpi_model.json",                "Targets KPI por turno y escuadría (producción esperada, velocidad, eficiencia)"],
            ["escuadria_potential.json",       "Potencial teórico de producción por escuadría y velocidad de línea"],
            ["consumo_programa.json",          "Consumo y programa de producción por escuadría"],
            ["fo_restricciones_config.json",   "Parámetros físicos: alto/ancho stacker, umbrales trimmer1/trimmer2, velocidad máx trimmer, factores de derating stacker"],
            ["velocidades_Lugloader.json",     "Velocidades calibradas reales del lugloader por escuadría (tabla de referencia)"],
            ["Velocidades Sorter.xlsx",        "Velocidades del sorter por escuadría (Excel de calibración)"],
            ["indicadores_turnos.sqlite3",     "Historial de KPIs por turno: producción, eficiencia, velocidad, grado, humedad — base SQLite local"],
            ["data/offline_data/sensor_config.json", "Snapshot de sensor_config de MongoDB para modo offline"],
            ["data/offline/*.json",           "Snapshots del estado operacional (stats hoy, historial turnos, catálogo, piezas STOMP, bins) — se actualizan cada 60 s"],
        ],
        col_widths=[5.5, 12.5]
    )

    # ── 8. SEÑALES DERIVADAS ──────────────────────────────────────────────────
    heading1(doc, "8. Señales Derivadas y Calculadas")
    body(doc, (
        "Estas señales no son datos crudos de sensores sino métricas calculadas "
        "en tiempo real por el backend a partir de las fuentes anteriores."
    ))
    add_table(doc,
        ["Señal / KPI", "Cómo se calcula", "Endpoint o fuente"],
        [
            ["Velocidad de línea instantánea (lpm)",  "Conteo de piezas en ventana de 1 min sobre timestamps de datalogger_products",  "/api/stats/today"],
            ["Velocidad promedio 10 min (lpm)",        "Ídem, ventana de 10 minutos",                                                   "/api/stats/today"],
            ["% Ocupación de bins",                    "Bins activos vs habilitados en bin_status",                                     "/api/reports/bins_live"],
            ["Brechas de alimentación",                "Diferencia entre timestamps de piezas consecutivas vs intervalo nominal",       "/api/brechas-alimentacion"],
            ["Eficiencia de stacker 1",                "Capas efectivas / capas objetivo en paquetes descargados (datalogger_packages)", "/api/stats/today"],
            ["Tiempo de paro acumulado",               "Gaps entre timestamps de piezas + line_infos type 1/2 con ventana de 5 min",   "/api/stats/today"],
            ["Piezas rechazadas / %",                  "Conteo de reject=true en datalogger_products en el período",                   "/api/stats/today"],
            ["Contador STOMP en tiempo real",          "Conteo de mensajes en /exchange/model/datalogger_product.*.create desde inicio", "/api/pieces/counter-calibration"],
        ],
        col_widths=[5.0, 7.5, 5.5]
    )

    # ── 9. PARÁMETROS FÍSICOS CONFIGURABLES ───────────────────────────────────
    heading1(doc, "9. Parámetros Físicos Configurables de la Línea")
    body(doc, "Archivo: fo_restricciones_config.json — editables sin reiniciar el backend.")
    add_table(doc,
        ["Parámetro", "Valor default", "Descripción"],
        [
            ["alto_stacker_mm",                "1100.0 mm",  "Alto máximo del paquete en stacker"],
            ["ancho_stacker_mm",               "1200.0 mm",  "Ancho máximo del paquete en stacker"],
            ["trimmer1_ref_width_mm",          "120.0 mm",   "Ancho de referencia para Trimmer 1"],
            ["trimmer2_threshold_thickness_mm","25.0 mm",    "Espesor umbral para activar Trimmer 2"],
            ["trimmer2_low_thickness_mm",      "25.0 mm",    "Espesor mínimo de operación Trimmer 2"],
            ["trimmer2_high_thickness_mm",     "32.0 mm",    "Espesor máximo de operación Trimmer 2"],
            ["trimmer_max_lpm",                "170.0 lpm",  "Velocidad máxima del trimmer en piezas/minuto"],
            ["stacker1_share_percent",         "65 %",       "Porcentaje de piezas asignadas a Stacker 1"],
            ["stacker1_derating_factor",       "0.80",       "Factor de capacidad efectiva de Stacker 1"],
            ["stacker2_derating_factor",       "1.00",       "Factor de capacidad efectiva de Stacker 2"],
        ],
        col_widths=[6.0, 3.5, 8.5]
    )

    # ── 10. TABLA RESUMEN ACCESO ──────────────────────────────────────────────
    heading1(doc, "10. Tabla Resumen — Fuentes de Datos y Método de Acceso")
    add_table(doc,
        ["Fuente", "Protocolo/Tecnología", "Disponibilidad", "Latencia"],
        [
            ["Sensores de pieza (MongoDB)",    "PyMongo / REST API",  "Online (red)",    "< 100 ms"],
            ["Eventos de línea (MongoDB)",     "PyMongo / REST API",  "Online (red)",    "< 100 ms"],
            ["Paquetes evacuados (MongoDB)",   "PyMongo / REST API",  "Online (red)",    "< 100 ms"],
            ["Estado de buzones (MongoDB)",    "PyMongo / REST API",  "Online (red)",    "< 100 ms"],
            ["Streaming piezas (STOMP)",       "STOMP over TCP",      "Online (red)",    "< 50 ms (push)"],
            ["Streaming bins (STOMP)",         "STOMP over TCP",      "Online (red)",    "< 50 ms (push)"],
            ["Catálogos (MongoDB)",            "PyMongo / REST API",  "Online (red)",    "< 200 ms"],
            ["Configuración local (JSON)",     "Lectura de archivo",  "Siempre (local)", "< 1 ms"],
            ["Historial de turnos (SQLite)",   "SQLite3",             "Siempre (local)", "< 5 ms"],
            ["Snapshot offline (JSON)",        "Lectura de archivo",  "Siempre (local)", "< 1 ms"],
            ["Señales derivadas (API)",        "HTTP REST",           "Online (backend)", "< 500 ms"],
        ],
        col_widths=[4.8, 4.2, 3.5, 3.5]
    )

    # ── Pie de página ─────────────────────────────────────────────────────────
    for section in doc.sections:
        footer = section.footer
        fp = footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fr = fp.add_run(f"DryMill 2.0 — Informe de Sensores y Fuentes de Datos — {datetime.now().strftime('%d/%m/%Y')}")
        fr.font.size = Pt(8)
        fr.font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)

    doc.save(OUTPUT_PATH)
    print(f"[OK] Informe generado: {os.path.abspath(OUTPUT_PATH)}")


if __name__ == "__main__":
    build_document()
