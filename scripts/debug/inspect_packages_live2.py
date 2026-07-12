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

# 1. Bins full y sus package_ids
full_bins = list(db.bin_statuses.find({"status": "full"}, {"bin_id": 1, "package_id": 1}))
full_pkg_ids = [b.get("package_id") for b in full_bins if b.get("package_id")]
print(f"Bins full: {len(full_bins)} | pkg_ids: {full_pkg_ids[:8]}")

# 2. Para cada pkg_id de bin_full, ver si tiene evacuate=True
print("\n--- cruce bin_full vs evacuate ---")
for b in full_bins[:8]:
    pid = b.get("package_id")
    bid = b.get("bin_id")
    if not pid:
        continue
    cnt_all = db.datalogger_products.count_documents({"package_id": pid})
    cnt_evac = db.datalogger_products.count_documents({"package_id": pid, "evacuate": True})
    print(f"  bin={bid} pkg={pid} piezas={cnt_all} evacuate=True:{cnt_evac}")

# 3. package_ids activos en 48h SIN evacuate=True -> candidatos a manual
print("\n--- candidatos manuales (sin evacuate=True) ---")
recent_evac_docs = list(
    db.datalogger_products.find(
        {"created_at": {"$gte": window_start}},
        {"package_id": 1, "evacuate": 1}
    ).limit(5000)
)
pkg_has_evac = set()
pkg_all = set()
for d in recent_evac_docs:
    pid = d.get("package_id")
    if pid is None:
        continue
    pkg_all.add(pid)
    if d.get("evacuate") is True:
        pkg_has_evac.add(pid)

pkg_without_evac = [p for p in pkg_all if p not in pkg_has_evac]
print(f"  pkg_ids distintos 48h: {len(pkg_all)}")
print(f"  pkg_ids CON evacuate=True: {len(pkg_has_evac)}")
print(f"  pkg_ids SIN evacuate=True: {len(pkg_without_evac)}")
print(f"  Muestra SIN evacuate: {pkg_without_evac[:10]}")

# 4. Ver una pieza de un package sin evacuate para entender si fue manual
if pkg_without_evac:
    sample_pid = pkg_without_evac[0]
    sample_piece = db.datalogger_products.find_one(
        {"package_id": sample_pid},
        sort=[("created_at", -1)]
    )
    print(f"\n--- Ultima pieza de pkg {sample_pid} (sin evacuate) ---")
    print(json.dumps(sample_piece, cls=Enc, indent=2))

# 5. Ver coleccion operations
ops_count = db.operations.count_documents({})
print(f"\n--- operations total: {ops_count} ---")
if ops_count > 0:
    op = db.operations.find_one(sort=[("_id", -1)])
    print(json.dumps(op, cls=Enc, indent=2)[:800])
