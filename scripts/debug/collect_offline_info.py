import pymongo
import json
from bson import ObjectId
from datetime import datetime
from bs4 import BeautifulSoup
import os

class MongoEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, ObjectId): return str(obj)
        if isinstance(obj, datetime): return obj.isoformat()
        return str(obj)

def collect_offline_data():
    target = "192.168.22.10"
    db_name = "dry_mill"
    out_dir = "offline_data"
    os.makedirs(out_dir, exist_ok=True)
    
    print(f"Recopilando información maestra para trabajo offline...")
    
    client = pymongo.MongoClient(target, port=27017)
    db = client[db_name]
    
    # 1. Colecciones Maestras
    for col in ['products', 'sorts', 'bin_statuses', 'serial_numbers', 'lengths', 'turns']:
        print(f"  - Descargando {col}...")
        data = list(db[col].find())
        with open(f"{out_dir}/{col}.json", "w", encoding='utf-8') as f:
            json.dump(data, f, cls=MongoEncoder, indent=2)

    # 2. Sensor Config desde HTML
    print("  - Extrayendo sensores desde HTML...")
    try:
        with open('display_index_source.html', 'r', encoding='utf-8') as f:
            soup = BeautifulSoup(f.read(), 'html.parser')
            props = json.loads(soup.find('div', {'data-react-class':'Historic'})['data-react-props'])
            with open(f"{out_dir}/sensor_config.json", "w", encoding='utf-8') as f:
                json.dump(props.get('sensors', {}), f, indent=2)
    except:
        print("    [!] No se pudo extraer la config de sensores.")

    print(f"\n¡LISTO! Toda la información maestra necesaria está en la carpeta '{out_dir}'.")

if __name__ == "__main__":
    collect_offline_data()
