"""
Verifica si package_ids de bins full tienen o no evacuate=True
usando una sola agregación en la ventana de tiempo (evita N+1 queries lentas).
"""
import pymongo
import json
from bson import ObjectId
from datetime import datetime, timedelta


class Enc(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, ObjectId):
            return str(o)
        if isinstance(o, datetime):
            return o.isoformat()
        return str(o)


client = pymongo.MongoClient("192.168.22.10", 27017, serverSelectionTimeoutMS=5000)
db = client.dry_mill
now = datetime.now()
window_start = now - timedelta(hours=48)

print(f"Ventana: {window_start} -> {now}\n")

# Una sola agregación: agrupar por package_id y ver si alguna pieza tiene evacuate=True
pipeline = [
    {"$match": {"created_at": {"$gte": window_start}}},
    {"$group": {
        "_id": "$package_id",
        "max_evacuate": {"$max": "$evacuate"},
        "pieces": {"$sum": 1},
        "bin_id": {"$last": "$bin_id"},
        "last_created": {"$max": "$created_at"},
    }},
    {"$sort": {"last_created": -1}},
    {"$limit": 60},
]

print("Ejecutando agregación en datalogger_products (48h)...")
results = list(db.datalogger_products.aggregate(pipeline, allowDiskUse=True))
print(f"package_ids distintos en ventana: {len(results)}\n")

with_evac = [r for r in results if r.get("max_evacuate") is True]
without_evac = [r for r in results if r.get("max_evacuate") is not True]

print(f"CON evacuate=True  (auto):   {len(with_evac)}")
print(f"SIN evacuate=True  (manual?): {len(without_evac)}")

print("\n--- Muestra CON evacuate=True ---")
for r in with_evac[:5]:
    print(f"  pkg={r['_id']} bin={r['bin_id']} piezas={r['pieces']} last={r['last_created']}")

print("\n--- Muestra SIN evacuate=True ---")
for r in without_evac[:10]:
    print(f"  pkg={r['_id']} bin={r['bin_id']} piezas={r['pieces']} last={r['last_created']}")

# Ver bin_statuses de los packages sin evacuate
print("\n--- bin_statuses actual para pkgs SIN evacuate ---")
pkg_ids_without = [r["_id"] for r in without_evac]
bin_docs = list(db.bin_statuses.find({"package_id": {"$in": pkg_ids_without}}, {"bin_id": 1, "package_id": 1, "status": 1, "fill_percentage": 1}))
for b in bin_docs[:10]:
    print(f"  bin={b.get('bin_id')} pkg={b.get('package_id')} status={b.get('status')} fill={b.get('fill_percentage', 0):.1f}%")
