import pymongo
from datetime import timedelta


def to_float(value, default=0.0):
    try:
        return float(value)
    except Exception:
        return default


client = pymongo.MongoClient("192.168.22.10", 27017, serverSelectionTimeoutMS=5000)
db = client.dry_mill

last_doc = db.datalogger_products.find_one(sort=[("created_at", -1)], projection={"created_at": 1})
if not last_doc or not last_doc.get("created_at"):
    raise SystemExit("No hay created_at reciente en datalogger_products")

end_dt = last_doc["created_at"]
start_dt = end_dt - timedelta(hours=8)

print(f"Ventana analizada: {start_dt} -> {end_dt}")

pipeline = [
    {
        "$match": {
            "created_at": {"$gte": start_dt, "$lte": end_dt},
            "reject": {"$ne": True},
            "bin_id": {"$gte": 1, "$lte": 30},  # Stacker 1
            "package_id": {"$gt": 0},
        }
    },
    {
        "$group": {
            "_id": "$package_id",
            "bin_id": {"$last": "$bin_id"},
            "pieces": {"$sum": 1},
            "has_evacuate": {"$max": "$evacuate"},
            "last_dt": {"$max": "$created_at"},
            "cfg_layers": {"$last": "$package_size.layers"},
            "cfg_qty": {"$last": "$package_size.product_quantity"},
        }
    },
    {"$sort": {"last_dt": -1}},
    {"$limit": 300},
]

rows = list(db.datalogger_products.aggregate(pipeline, allowDiskUse=True))
active_pkg_ids = {
    d.get("package_id")
    for d in db.bin_statuses.find({"bin_id": {"$gte": 1, "$lte": 30}}, {"package_id": 1})
    if d.get("package_id")
}

# Solo paquetes ya descargados
closed_rows = [r for r in rows if r.get("_id") not in active_pkg_ids]

valid = []
for r in closed_rows:
    cfg_layers = to_float(r.get("cfg_layers"), 0.0)
    cfg_qty = to_float(r.get("cfg_qty"), 0.0)
    pieces = to_float(r.get("pieces"), 0.0)
    if cfg_layers > 0 and cfg_qty > 0:
        layers_eff = pieces * cfg_layers / cfg_qty
        valid.append(
            {
                "package_id": r.get("_id"),
                "bin_id": r.get("bin_id"),
                "pieces": int(pieces),
                "cfg_layers": cfg_layers,
                "cfg_qty": cfg_qty,
                "layers_eff": layers_eff,
                "has_evacuate": bool(r.get("has_evacuate") is True),
            }
        )

print(f"Paquetes stacker1 en ventana: {len(rows)}")
print(f"Paquetes cerrados (descargados): {len(closed_rows)}")
print(f"Paquetes con metadata de capas: {len(valid)}")

if not valid:
    print("Sin datos suficientes para capas efectivas")
    raise SystemExit(0)

total_layers_eff = sum(v["layers_eff"] for v in valid)
total_layers_cfg = sum(v["cfg_layers"] for v in valid)
ratio = (total_layers_eff / total_layers_cfg * 100.0) if total_layers_cfg > 0 else 0.0

full_like = [v for v in valid if v["pieces"] >= (0.95 * v["cfg_qty"])]
partial = [v for v in valid if v["pieces"] < (0.95 * v["cfg_qty"])]

full_layers_eff = sum(v["layers_eff"] for v in full_like)
full_layers_cfg = sum(v["cfg_layers"] for v in full_like)
full_ratio = (full_layers_eff / full_layers_cfg * 100.0) if full_layers_cfg > 0 else 0.0

partial_layers_eff = sum(v["layers_eff"] for v in partial)
partial_layers_cfg = sum(v["cfg_layers"] for v in partial)
partial_ratio = (partial_layers_eff / partial_layers_cfg * 100.0) if partial_layers_cfg > 0 else 0.0

print("\nResumen Stacker 1")
print(f"Layers efectivos acumulados: {total_layers_eff:.2f}")
print(f"Layers objetivo acumulados: {total_layers_cfg:.2f}")
print(f"Efectividad de stackeo: {ratio:.2f}%")
print(
    f"Paquetes completos (>=95%): {len(full_like)} | "
    f"layers_eff={full_layers_eff:.2f}/{full_layers_cfg:.2f} -> {full_ratio:.2f}%"
)
print(
    f"Paquetes parciales (<95%): {len(partial)} | "
    f"layers_eff={partial_layers_eff:.2f}/{partial_layers_cfg:.2f} -> {partial_ratio:.2f}%"
)

print("\nMuestra de paquetes")
for v in valid[:12]:
    mode = "AUTO" if v["has_evacuate"] else "MANUAL"
    print(
        f"pkg={v['package_id']} bin={v['bin_id']} piezas={v['pieces']} "
        f"Lcfg={v['cfg_layers']:.0f} Qcfg={v['cfg_qty']:.0f} "
        f"Leff={v['layers_eff']:.2f} mode={mode}"
    )
