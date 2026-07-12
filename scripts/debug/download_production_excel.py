import pymongo
import pandas as pd
from datetime import datetime, timedelta
import sys
import argparse

def download_data(start_date, end_date):
    target = "192.168.22.10"
    db_name = "dry_mill"
    
    print(f"Connecting to {target}...")
    try:
        client = pymongo.MongoClient(target, port=27017, serverSelectionTimeoutMS=5000)
        db = client[db_name]
        
        # 1. Map product info
        print("Fetching product metadata...")
        products = {str(p['_id']): p.get('name', 'N/A') for p in db.products.find()}
        
        # 2. Build Query
        query = {}
        if start_date and end_date:
            try:
                dt_start = datetime.strptime(start_date, "%Y-%m-%d")
                dt_end = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
                query['created_at'] = {"$gte": dt_start, "$lt": dt_end}
                print(f"Querying production from {start_date} to {end_date}...")
            except ValueError:
                print("Error: Format must be YYYY-MM-DD")
                return

        # 3. Fetch from datalogger_products
        cursor = db.datalogger_products.find(query).sort("created_at", -1)
        data = []
        count = 0
        for doc in cursor:
            p_id = str(doc.get('product_id'))
            item = {
                'Fecha/Hora': doc.get('created_at'),
                'ID': str(doc.get('_id')),
                'Buzón': doc.get('bin_id'),
                'Largo [mm]': doc.get('length'),
                'ID Producto': p_id,
                'Nombre Producto': products.get(p_id, 'Desconocido'),
                'Paquete': doc.get('package_size')
            }
            data.append(item)
            count += 1
            if count % 1000 == 0:
                print(f"  - Downloaded {count} records...")

        if not data:
            print("No data found for the specified range.")
            return

        # 4. Save to Excel
        df = pd.DataFrame(data)
        out_file = f"Produccion_{start_date}_a_{end_date}.xlsx" if start_date else f"Produccion_Full_{datetime.now().strftime('%Y%m%d')}.xlsx"
        
        print(f"Saving {len(df)} records to {out_file}...")
        with pd.ExcelWriter(out_file, engine='xlsxwriter') as writer:
            df.to_excel(writer, index=False, sheet_name='Produccion')
            
            # Formatting
            workbook = writer.book
            worksheet = writer.sheets['Produccion']
            header_format = workbook.add_format({'bold': True, 'bg_color': '#30475E', 'font_color': 'white', 'border': 1})
            date_format = workbook.add_format({'num_format': 'yyyy-mm-dd hh:mm:ss'})
            
            for col_num, value in enumerate(df.columns.values):
                worksheet.write(0, col_num, value, header_format)
                worksheet.set_column(col_num, col_num, 20)
            
            worksheet.set_column(0, 0, 22, date_format)

        print(f"Done! Excel file saved: {out_file}")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download Drymill production from Tisa Server")
    parser.add_argument("--start", help="Start date (YYYY-MM-DD)", default=None)
    parser.add_argument("--end", help="End date (YYYY-MM-DD)", default=None)
    
    args = parser.parse_args()
    
    if not args.start or not args.end:
        print("Se requiere fecha de inicio y fin (Ej: --start 2024-01-01 --end 2024-03-01)")
    else:
        download_data(args.start, args.end)
