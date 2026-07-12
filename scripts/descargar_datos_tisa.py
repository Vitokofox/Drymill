#!/usr/bin/env python3
"""
Script para descargar datos de TISA MongoDB en un rango de fechas.
Genera un archivo CSV con las columnas solicitadas:
fecha, hora, producto, escuadria, espesor, ancho, largo, grado, humedo, B. Lejano[mm], B. Cercano [mm], Buzon, rechazo
"""

import os
import sys
import argparse
from datetime import datetime, timedelta
import pandas as pd
import pymongo
from dotenv import load_dotenv

# Cargar variables de entorno del archivo .env
load_dotenv()

# Configuraciones por defecto
TISA_HOST = os.getenv("TISA_HOST", "192.168.22.10")
MONGO_PORT = int(os.getenv("MONGO_PORT", 27017))
DB_NAME = "dry_mill"
COLLECTION_NAME = "datalogger_products"
DEFAULT_TIMEZONE = "America/Santiago"

def parse_args():
    parser = argparse.ArgumentParser(description="Exportar datos de TISA en un rango de fechas a CSV.")
    parser.add_argument("--start", required=False, help="Fecha inicio en formato YYYY-MM-DD o YYYY-MM-DD HH:MM:SS (local)")
    parser.add_argument("--end", required=False, help="Fecha fin en formato YYYY-MM-DD o YYYY-MM-DD HH:MM:SS (local)")
    parser.add_argument("--output", default="datos_tisa_exportados.csv", help="Nombre del archivo CSV de salida")
    parser.add_argument("--host", default=TISA_HOST, help=f"IP/Host de MongoDB (default: {TISA_HOST})")
    parser.add_argument("--port", type=int, default=MONGO_PORT, help=f"Puerto de MongoDB (default: {MONGO_PORT})")
    return parser.parse_args()

def get_timezone_offset():
    """Calcula la diferencia horaria actual con respecto a UTC."""
    diff = datetime.utcnow() - datetime.now()
    return round(diff.total_seconds() / 3600)

def main():
    args = parse_args()
    
    # Si no se entregan fechas, pedirlas de forma interactiva
    start_str = args.start
    end_str = args.end
    
    if not start_str:
        start_str = input("Ingrese fecha de inicio (Ej: 2026-06-20 o 2026-06-20 08:00:00): ").strip()
    if not end_str:
        end_str = input("Ingrese fecha de fin (Ej: 2026-06-22 o 2026-06-22 20:00:00): ").strip()
        
    try:
        # Resolver formato de fecha inicio
        if len(start_str) == 10:
            start_local = datetime.strptime(start_str, "%Y-%m-%d").replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            start_local = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S")
            
        # Resolver formato de fecha fin
        if len(end_str) == 10:
            end_local = datetime.strptime(end_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59, microsecond=999999)
        else:
            end_local = datetime.strptime(end_str, "%Y-%m-%d %H:%M:%S")
    except ValueError as e:
        print(f"[ERROR] Formato de fecha inválido: {e}. Use YYYY-MM-DD o YYYY-MM-DD HH:MM:SS.")
        sys.exit(1)
        
    print(f"\n[INFO] Rango seleccionado (Hora Local):")
    print(f"       Inicio: {start_local}")
    print(f"       Fin:    {end_local}")
    
    # MongoDB almacena las fechas en UTC. Hacemos la conversión para la query.
    # Obtenemos el offset actual de la zona horaria de Chile/Santiago (usualmente UTC-4 o UTC-3)
    # Por defecto usaremos el offset dinámico calculado por el sistema
    offset_hours = get_timezone_offset()
    start_utc = start_local + timedelta(hours=offset_hours)
    end_utc = end_local + timedelta(hours=offset_hours)
    
    print(f"[INFO] Convertido a UTC para MongoDB query (Offset: {offset_hours} hrs):")
    print(f"       Inicio UTC: {start_utc.isoformat()}")
    print(f"       Fin UTC:    {end_utc.isoformat()}\n")
    
    print(f"[INFO] Conectando a TISA MongoDB en {args.host}:{args.port}...")
    try:
        client = pymongo.MongoClient(
            args.host,
            args.port,
            serverSelectionTimeoutMS=10000,
            connectTimeoutMS=10000,
            socketTimeoutMS=30000
        )
        client.server_info()
        print("[SUCCESS] Conectado exitosamente a MongoDB.")
    except Exception as e:
        print(f"[ERROR] No se pudo conectar a MongoDB: {e}")
        print("Asegúrese de estar en la red correcta o de que el servidor TISA esté encendido.")
        sys.exit(1)
        
    db = client[DB_NAME]
    collection = db[COLLECTION_NAME]
    
    # Query de búsqueda
    query = {
        "created_at": {
            "$gte": start_utc,
            "$lte": end_utc
        }
    }
    
    print("[INFO] Consultando cantidad de registros...")
    try:
        count = collection.count_documents(query)
        print(f"[INFO] Encontrados {count:,} registros para exportar.")
        
        if count == 0:
            print("[WARNING] No se encontraron registros en el rango de fechas indicado.")
            return
            
        print("[INFO] Descargando y procesando datos en lotes...")
        cursor = collection.find(query).sort("created_at", 1).batch_size(1000)
        
        processed_data = []
        for i, doc in enumerate(cursor):
            # 1. Convertir fecha UTC a Local para visualización
            created_at_utc = doc.get("created_at")
            if created_at_utc and isinstance(created_at_utc, datetime):
                created_at_local = created_at_utc - timedelta(hours=offset_hours)
                fecha = created_at_local.strftime("%Y-%m-%d")
                hora = created_at_local.strftime("%H:%M:%S")
            else:
                fecha = "N/A"
                hora = "N/A"
                
            # 2. Producto
            product = doc.get("product") or {}
            producto_nombre = product.get("name") or product.get("product_name") or product.get("description") or "Sin clasificación"
            
            # 3. Escuadria nominal
            thickness_nom = product.get("thickness", {}).get("nominal") or product.get("thickness_nominal")
            width_nom = product.get("width", {}).get("nominal") or product.get("width_nominal")
            if thickness_nom is not None and width_nom is not None:
                escuadria = f"{int(round(float(thickness_nom)))}x{int(round(float(width_nom)))}"
            else:
                escuadria = "N/A"
                
            # 4. Sensores y dimensiones
            sensors = doc.get("sensors") or {}
            espesor = sensors.get("thickness_sensor", {}).get("value") or thickness_nom or 0
            ancho = sensors.get("width_sensor", {}).get("value") or width_nom or 0
            
            # Largo
            length_obj = doc.get("length") or {}
            largo = length_obj.get("nominal") or length_obj.get("value") or doc.get("measured_length") or sensors.get("length_sensor", {}).get("value") or 0
            
            # 5. Clasificaciones de Calidad y Humedad
            grado = product.get("grade", {}).get("name") or product.get("grade") or "N/A"
            humedo = product.get("humidity", {}).get("name") or product.get("humidity") or "N/A"
            
            # 6. Bordes (Cercano y Lejano)
            b_lejano = sensors.get("edge_far_sensor", {}).get("value") or sensors.get("edge_sensor", {}).get("value") or 0
            b_cercano = sensors.get("edge_near_sensor", {}).get("value") or sensors.get("edge_sensor", {}).get("value") or 0
            
            # 7. Buzón y Rechazo
            buzon = doc.get("bin_id")
            rechazo = 1 if doc.get("reject") is True else 0
            
            processed_data.append({
                "fecha": fecha,
                "hora": hora,
                "producto": producto_nombre,
                "escuadria": escuadria,
                "espesor": espesor,
                "ancho": ancho,
                "largo": int(round(float(largo))) if largo else 0,
                "grado": grado,
                "humedo": humedo,
                "B. Lejano[mm]": b_lejano,
                "B. Cercano [mm]": b_cercano,
                "Buzon": buzon,
                "rechazo": rechazo
            })
            
            if (i + 1) % 5000 == 0:
                print(f"  Procesados: {i + 1:,} / {count:,} registros...")
                
        print(f"[INFO] Procesados: {len(processed_data):,} registros en total.")
        
        # Crear DataFrame y guardar a CSV
        df = pd.DataFrame(processed_data)
        
        print(f"[INFO] Guardando datos en {args.output}...")
        df.to_csv(args.output, index=False, encoding="utf-8-sig")
        
        file_size_kb = os.path.getsize(args.output) / 1024
        print(f"[SUCCESS] Archivo guardado: {args.output} ({file_size_kb:,.1f} KB)")
        
    except Exception as e:
        print(f"[ERROR] Error durante la extracción de datos: {e}")
    finally:
        client.close()

if __name__ == "__main__":
    main()
