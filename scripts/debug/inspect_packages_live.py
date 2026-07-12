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
window = now - timedelta(hours=48)

# 1. Piezas con evacuate=True en las últimas 48h
evac = list(
    db.datalogger_products.find(
        {"created_at": {"$gte": window}, "evacuate": True},
        {"package_id": 1, "bin_id": 1, "created_at": 1, "evacuate": 1},
    )
    .sort("created_at", -1)
    .limit(20)
)
print(f"[1] Piezas evacuate=True ultimas 48h: {len(evac)}")
for e in evac[:5]:
    print("   ", json.dumps(e, cls=Enc))

# 2. Bins full actuales con sus package_ids
full_bins = list(db.bin_statuses.find({"status": "full"}, {"bin_id": 1, "package_id": 1}))
print(f"\n[2] Bins full: {len(full_bins)}")
full_pkg_ids = [b.get("package_id") for b in full_bins if b.get("package_id")]
print("    package_ids:", full_pkg_ids[:10])

# 3. Para cada bin full, verificar si su package_id tiene evacuate=True
print("\n[3] Cruce bin_full <-> evacuate=True:")
for b in full_bins[:8]:
    pid = b.get("package_id")
    bid = b.get("bin_id")
    if not pid:
        continue
    cnt_all = db.datalogger_products.count_documents({"package_id": pid})
    cnt_evac = db.datalogger_products.count_documents({"package_id": pid, "evacuate": True})
    print(f"    bin={bid}  pkg={pid}  total_piezas={cnt_all}  evacuate=True: {cnt_evac}")

# 4. Última pieza de un package_id de bin full (sin evacuate)
print("\n[4] Ultima pieza de pkg sin evacuate=True (sample):")
sample_pkg = full_pkg_ids[0] if full_pkg_ids else None
if sample_pkg:
    last_piece = db.datalogger_products.find_one(
        {"package_id": sample_pkg}, sort=[("created_at", -1)]
    )
    if last_piece:
        print(json.dumps(last_piece, cls=Enc, indent=2))

# 5. Colección operations - ver si hay algo de evacuación manual
ops_count = db.operations.count_documents({})
print(f"\n[5] operations total: {ops_count}")
if ops_count > 0:
    op = db.operations.find_one(sort=[("_id", -1)])
    print("    sample:", json.dumps(op, cls=Enc, indent=2)[:500])

# 6. tally_cache.packages recientes
try:
    tc_db = client.tally_cache
    tc_count = tc_db.packages.count_documents({})
    print(f"\n[6] tally_cache.packages total: {tc_count}")
    if tc_count > 0:
        tc_doc = tc_db.packages.find_one(sort=[("_id", -1)])
        print("    sample:", json.dumps(tc_doc, cls=Enc, indent=2)[:600])
except Exception as e:
    print(f"\n[6] tally_cache error: {e}")
