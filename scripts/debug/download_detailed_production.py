import pymongo
import pandas as pd
from datetime import datetime, timedelta
import argparse
import sys
import gc

def download_detailed(start_date, end_date):
    target = "192.168.22.10"
    db_name = "dry_mill"
    
    print(f"Conectando a {target}...")
    try:
        client = pymongo.MongoClient(target, port=27017, serverSelectionTimeoutMS=10000)
        db = client[db_name]
        
        # 1. Metadatos de productos (caché en memoria)
        print("Cargando definiciones de productos...")
        products_cache = {str(p['_id']): p for p in db.products.find()}
        
        # 2. Query
        dt_start = datetime.strptime(start_date, "%Y-%m-%d")
        dt_end = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
        query = {'created_at': {"$gte": dt_start, "$lt": dt_end}}
        
        # 3. Descarga por bloques para evitar saturar memoria
        print(f"Descargando datos desde {start_date} hasta {end_date}...")
        cursor = db.datalogger_products.find(query).sort("created_at", 1).batch_size(2000)
        
        all_data = []
        count = 0
        total_found = db.datalogger_products.count_documents(query)
        print(f"Total registros encontrados: {total_found}")

        for doc in cursor:
            p_id = str(doc.get('product_id'))
            p = products_cache.get(p_id, {})
            s = doc.get('sensors', {})
            
            row = {
                'Creado en': doc.get('created_at'),
                'ID Buzón': doc.get('bin_id'),
                'Rechazado': 'SÍ' if doc.get('reject') else 'NO',
                'Largo medido [mm]': doc.get('length'),
                'Nombre producto': p.get('name', 'N/A'),
                'Ancho producto [mm]': p.get('width_nominal', 'N/A'),
                'Espesor producto [mm]': p.get('thickness_nominal', 'N/A'),
                'Largo producto [mm]': p.get('length_nominal', 'N/A'),
                'Grado producto': p.get('grade', 'N/A'),
                'Ancho [mm]': s.get('width_sensor', {}).get('value', 'N/A'),
                'Espesor [mm]': s.get('thickness_sensor', {}).get('value', 'N/A'),
                'Marca grado': s.get('grading_sensor', {}).get('mark_id', 'N/A'),
                'Marca humedad': s.get('moisture_sensor', {}).get('mark_id') or s.get('humidity_sensor', {}).get('mark_id', 'N/A'),
                'Marca de borde cercano [mm]': s.get('edge_near_sensor', {}).get('value') or s.get('edge_sensor', {}).get('value', 'N/A'),
                'Marca de borde lejano [mm]': s.get('edge_far_sensor', {}).get('value') or s.get('edge_sensor', {}).get('value', 'N/A')
            }
            all_data.append(row)
            count += 1
            if count % 50000 == 0:
                print(f"  - Procesados {count}/{total_found}...")
                gc.collect()

        if not all_data:
            print("No se encontraron registros.")
            return

        # 4. Generar Excel
        out_file = f"Reporte_DryMill_Premium_{start_date}_a_{end_date}.xlsx"
        print(f"Generando Excel ({len(all_data)} filas)... esto puede tardar unos minutos.")
        
        df = pd.DataFrame(all_data)
        
        # Guardado optimizado
        with pd.ExcelWriter(out_file, engine='xlsxwriter') as writer:
            df.to_excel(writer, index=False, sheet_name='Detalle_Produccion')
            workbook = writer.book
            worksheet = writer.sheets['Detalle_Produccion']
            
            # Formatos según imagen
            header_fmt = workbook.add_format({'bold': True, 'bg_color': '#30475E', 'font_color': 'white', 'border': 1})
            date_fmt = workbook.add_format({'num_format': 'yyyy-mm-dd hh:mm:ss'})
            
            for i, col in enumerate(df.columns):
                worksheet.write(0, i, col, header_fmt)
                width = 20 if 'Nombre' in col or 'Creado' in col else 15
                worksheet.set_column(i, i, width)
            
            worksheet.set_column(0, 0, 22, date_fmt)

        print(f"¡Proceso terminado! Archivo: {out_file}")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    args = parser.parse_args()
    download_detailed(args.start, args.end)
