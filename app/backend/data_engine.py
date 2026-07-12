import pymongo
import pandas as pd
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
import json
import argparse
import gc
import os
import re
import math


def safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize_borde_mm_for_volume(raw_mm):
    """
    Regla solicitada para cálculo:
    - Solo considerar valores mayores a 100 mm.
    - Redondear al pie superior (305 mm):
      100 -> 305, 400 -> 610, 700 -> 915.
    """
    mm_value = safe_float(raw_mm, 0.0)
    if mm_value <= 100:
        return 0.0
    return float(math.ceil(mm_value / 305.0) * 305)


def calc_borde_volume_m3(raw_borde_mm, ancho_mm, espesor_mm):
    borde_ajustado_mm = normalize_borde_mm_for_volume(raw_borde_mm)
    if borde_ajustado_mm <= 0:
        return 0.0

    a_mm = safe_float(ancho_mm, 0.0)
    e_mm = safe_float(espesor_mm, 0.0)
    if a_mm <= 0 or e_mm <= 0:
        return 0.0

    # mm^3 -> m^3
    volumen_m3 = (borde_ajustado_mm * a_mm * e_mm) / 1_000_000_000.0
    return round(volumen_m3, 6)


def parse_nombre_producto(nombre):
    """
    Parsea un nombre de producto y retorna:
    especie, escuadria, estado, largo_nominal, trozado.
    """
    resultado = {
        'especie': '',
        'escuadria': '',
        'estado': '',
        'largo_nominal': '',
        'trozado': ''
    }
    if not nombre or not isinstance(nombre, str):
        return resultado

    txt = nombre.strip()

    especie_match = re.match(r"^([A-Za-záéíóúüñÑ\s]+?)(?=\s*\d{2,3}\s*[xX]\s*\d{2,3})", txt)
    if especie_match:
        resultado['especie'] = especie_match.group(1).strip()
    else:
        partes = txt.split()
        resultado['especie'] = partes[0] if partes else ''

    escuadria_match = re.search(r"(\d{2,3})\s*[xX]\s*(\d{2,3})", txt)
    if escuadria_match:
        resultado['escuadria'] = f"{escuadria_match.group(1)}x{escuadria_match.group(2)}"

    estado_match = re.search(r"\(([^)]+)\)", txt)
    if estado_match:
        resultado['estado'] = estado_match.group(1).strip().lower()
    else:
        for palabra in ['seco', 'verde', 'kd', 'fresco']:
            if re.search(rf"\b{palabra}\b", txt, re.IGNORECASE):
                resultado['estado'] = palabra
                break

    largo_match = re.search(r"(\d{4})", txt)
    if largo_match:
        resultado['largo_nominal'] = largo_match.group(1)

    trozado_match = re.search(
        r"(solo\s+despunte|solo\s+trozado|sin\s+trozado|trozado\s+total|despunte|trozado)",
        txt,
        re.IGNORECASE,
    )
    if trozado_match:
        resultado['trozado'] = trozado_match.group(1).strip().lower()

    return resultado

def generate_report(start_date, end_date):
    target = "192.168.22.10"
    db_name = "dry_mill"
    
    print(f"Iniciando descarga maestra para {start_date} a {end_date}...")
    try:
        # 1. Extraer mapeos de Grado y Humedad desde el HTML
        print("Cargando mapeos de Sensores desde HTML...")
        grade_map = {}
        hum_map = {}
        script_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.abspath(os.path.join(script_dir, "..", ".."))
        html_path = os.path.join(project_root, "data", "display_index_source.html")
        with open(html_path, 'r', encoding='utf-8') as f:
            soup = BeautifulSoup(f.read(), 'html.parser')
            props_str = soup.find('div', {'data-react-class':'Historic'})['data-react-props']
            props = json.loads(props_str)
            sensors_cfg = props.get('sensors', {})
            for g in sensors_cfg.get('grades', []):
                grade_map[g.get('mark_id')] = g.get('name')
            for h in sensors_cfg.get('humiditys', []):
                hum_map[h.get('mark_id')] = h.get('name')

        client = pymongo.MongoClient(target, port=27017, serverSelectionTimeoutMS=10000)
        db = client[db_name]
        
        # 2. Construir Cátalogo Global de Productos (de Products + de Sorts)
        print("Construyendo catálogo global de productos...")
        product_catalog = {}
        
        # Desde la colección products
        for p in db.products.find():
            pid = str(p.get('_id'))
            product_catalog[pid] = p

        # Desde la colección sorts (históricos)
        for s in db.sorts.find():
            for sp in s.get('products', []):
                pid = str(sp.get('_id'))
                if pid not in product_catalog:
                    product_catalog[pid] = sp
        
        print(f"Catálogo cargado con {len(product_catalog)} productos.")

        # 3. Query de producción
        dt_start = datetime.strptime(start_date, "%Y-%m-%d")
        dt_end = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
        query = {'created_at': {"$gte": dt_start, "$lt": dt_end}}
        
        print(f"Descargando {start_date} -> {end_date}...")
        cursor = db.datalogger_products.find(query).sort("created_at", 1).batch_size(2000)
        
        all_data = []
        count = 0
        total = db.datalogger_products.count_documents(query)

        for doc in cursor:
            p_id = str(doc.get('product_id'))
            p = product_catalog.get(p_id, {})
            sensors = doc.get('sensors', {})
            nombre_producto = p.get('name', 'Desc: ' + p_id)
            parsed = parse_nombre_producto(nombre_producto)

            ancho_sensor = sensors.get('width_sensor', {}).get('value')
            espesor_sensor = sensors.get('thickness_sensor', {}).get('value')
            ancho_mm = ancho_sensor if ancho_sensor is not None else p.get('width_nominal')
            espesor_mm = espesor_sensor if espesor_sensor is not None else p.get('thickness_nominal')

            borde_cercano_mm = sensors.get('edge_near_sensor', {}).get('value') or sensors.get('edge_sensor', {}).get('value', 'N/A')
            borde_lejano_mm = sensors.get('edge_far_sensor', {}).get('value') or sensors.get('edge_sensor', {}).get('value', 'N/A')

            volumen_borde_cercano = calc_borde_volume_m3(borde_cercano_mm, ancho_mm, espesor_mm)
            volumen_borde_lejano = calc_borde_volume_m3(borde_lejano_mm, ancho_mm, espesor_mm)

            # Mapeo según imagen, resolviendo N/As
            row = {
                'Creado en': doc.get('created_at'),
                'ID Buzón': doc.get('bin_id'),
                'Rechazado': 'SÍ' if doc.get('reject') else 'NO',
                'Largo medido [mm]': doc.get('length'),
                'Nombre producto': nombre_producto,
                'Especie': parsed.get('especie', ''),
                'Escuadria': parsed.get('escuadria', ''),
                'Estado': parsed.get('estado', ''),
                'Largo nominal': parsed.get('largo_nominal', ''),
                'Trozado': parsed.get('trozado', ''),
                'Ancho producto [mm]': p.get('width_nominal', 'N/A'),
                'Espesor producto [mm]': p.get('thickness_nominal', 'N/A'),
                'Largo producto [mm]': p.get('length_nominal', 'N/A'),
                'Grado producto': p.get('grade', 'N/A'),
                'Ancho [mm]': sensors.get('width_sensor', {}).get('value', 'N/A'),
                'Espesor [mm]': sensors.get('thickness_sensor', {}).get('value', 'N/A'),
                'Marca grado': grade_map.get(sensors.get('grading_sensor', {}).get('mark_id'), 'N/A'),
                'Marca humedad': hum_map.get(sensors.get('moisture_sensor', {}).get('mark_id') or sensors.get('humidity_sensor', {}).get('mark_id'), 'N/A'),
                'Marca de borde cercano [mm]': borde_cercano_mm,
                'Marca de borde lejano [mm]': borde_lejano_mm,
                'Volumen borde cercano [m3]': volumen_borde_cercano,
                'Volumen borde lejano [m3]': volumen_borde_lejano,
            }
            all_data.append(row)
            count += 1
            if count % 100000 == 0:
                print(f"  - Procesados {count}/{total}...")
                gc.collect()
        if not all_data:
            print("No hay datos.")
            return

        # 4. Excel Final
        out_file = f"Reporte_DryMill_FINAL_v2.0_{start_date}_a_{end_date}.xlsx"
        print(f"Guardando Excel con {len(all_data)} registros...")
        
        df = pd.DataFrame(all_data)
        with pd.ExcelWriter(out_file, engine='xlsxwriter') as writer:
            df.to_excel(writer, index=False, sheet_name='Detalle_Produccion')
            workbook = writer.book
            worksheet = writer.sheets['Detalle_Produccion']
            
            header_fmt = workbook.add_format({'bold': True, 'bg_color': '#1D2D50', 'font_color': 'white', 'border': 1})
            date_fmt = workbook.add_format({'num_format': 'yyyy-mm-dd hh:mm:ss'})
            
            for i, col in enumerate(df.columns):
                worksheet.write(0, i, col, header_fmt)
                worksheet.set_column(i, i, 18)
            worksheet.set_column(0, 0, 22, date_fmt)

        print(f"¡Terminado! Archivo: {out_file}")

    except Exception as e:
        print(f"Error fatal: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    args = parser.parse_args()
    generate_report(args.start, args.end)
