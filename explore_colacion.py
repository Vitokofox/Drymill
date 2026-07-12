import pymongo, json
from datetime import datetime

c = pymongo.MongoClient("192.168.22.10", 27017, serverSelectionTimeoutMS=5000)
db = c["dry_mill"]

# Ver últimos registros de dead_time_reasons buscando colación
print("=== BÚSQUEDA DE COLACIÓN EN DEAD_TIME_REASONS ===")
for doc in db.dead_time_reasons.find().sort("reason", -1):
    text = doc.get("text", "")
    reason = doc.get("reason", 0)
    if any(x in text.lower() for x in ["cola", "descan", "break", "lunch", "almuerz", "pausa"]):
        print(f"★ FOUND: type={doc['type']}, reason={reason:3d}, text={text}")

# Ver todas las colecciones
print("\n=== COLECCIONES DISPONIBLES ===")
collections = db.list_collection_names()
print(collections)

# Ver si dead_time_settings existe
print("\n=== DEAD_TIME_SETTINGS ===")
if "dead_time_settings" in collections:
    doc = db.dead_time_settings.find_one()
    if doc:
        print(json.dumps({k: str(v)[:100] if not isinstance(v, (int, float, str, bool, type(None))) else v 
                         for k, v in doc.items()}, indent=2, ensure_ascii=False, default=str)[:1000])
else:
    print("No existe")

# Ver eventos recientes type=1 y type=2
print("\n=== ÚLTIMAS LÍNEAS_INFOS (type=1 falla, type=2 manual) ===")
for doc in db.line_infos.find().sort("_id", -1).limit(10):
    print(f"type={doc['type']}, reason={doc.get('reason')}, timestamp={doc.get('timestamp')}")

# Buscar en todas las colecciones referencias a colación
print("\n=== BÚSQUEDA EN TODAS COLECCIONES POR 'COLACION' ===")
for col_name in collections:
    try:
        cur = db[col_name].find({"$or": [
            {"text": {"$regex": "cola", "$options": "i"}},
            {"reason": {"$regex": "cola", "$options": "i"}},
            {"type": {"$regex": "cola", "$options": "i"}}
        ]}).limit(1)
        for doc in cur:
            print(f"{col_name}: FOUND")
    except:
        pass
