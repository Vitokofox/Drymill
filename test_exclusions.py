import json
from datetime import datetime, timedelta
import importlib.util
import pathlib

# Load main.py module
path = pathlib.Path('app/backend/main.py').resolve()
spec = importlib.util.spec_from_file_location('drymain', str(path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# Get shift info and time range
now = datetime.now()
shift = mod.get_shift_info(now)
utc_start = shift['start'] + mod.timedelta(hours=mod.UTC_OFFSET_HOURS)
utc_end = min(now, shift['end']) + mod.timedelta(hours=mod.UTC_OFFSET_HOURS)

print(f"SHIFT INFO:")
print(f"  Start: {shift['start']} -> UTC: {utc_start}")
print(f"  End: {shift['end']} -> UTC: {utc_end}")
print(f"  Colación: {shift['colacion_start']} - {shift['colacion_end']}")

# Get piece timestamps
cur = mod.db.datalogger_products.find(
    {'created_at': {'$gte': utc_start, '$lte': utc_end}},
    {'created_at': 1, 'reject': 1, 'stop': 1}
).sort('created_at', 1)

ts = []
for doc in cur:
    if doc.get('reject') is not True and doc.get('stop') is not True and isinstance(doc.get('created_at'), datetime):
        ts.append(doc['created_at'])

print(f"\nPIECES: {len(ts)} effective pieces in period")
if len(ts) > 0:
    print(f"  First: {ts[0]}")
    print(f"  Last: {ts[-1]}")

# Calculate with exclusions
stats = mod.get_empty_line_stats(
    ts,
    mod.safe_float(shift['target_lpm']),
    utc_start=utc_start,
    utc_end=utc_end,
    colacion_start=shift['colacion_start'],
    colacion_end=shift['colacion_end']
)

print(f"\n=== WOOD SHORTAGE STATS (with stop/colación exclusions) ===")
print(f"wood_shortage_minutes: {stats['wood_shortage_minutes']:.2f}")
print(f"wood_shortage_events: {stats['wood_shortage_events']}")
print(f"micro_gap_minutes: {stats['micro_gap_minutes']:.2f}")
print(f"micro_gap_events: {stats['micro_gap_events']}")
print(f"gap_events_ge_3s: {stats['gap_events_ge_3s']}")
print(f"gap_events_ge_5s: {stats['gap_events_ge_5s']}")
print(f"gap_events_ge_10s: {stats['gap_events_ge_10s']}")
print(f"nominal_gap_seconds: {stats['nominal_gap_seconds']:.4f}")
print(f"top_empty_gaps_count: {len(stats['top_empty_gaps'])}")

# Count stops in the period
print(f"\n=== STOPS AND BREAKS ===")
stops = list(mod.db.line_infos.find({
    "timestamp": {"$gte": utc_start, "$lte": utc_end},
    "type": {"$in": [1, 2]}
}, {"timestamp": 1, "type": 1}))
print(f"Type 1 (faults): {len([s for s in stops if s['type'] == 1])}")
print(f"Type 2 (manual): {len([s for s in stops if s['type'] == 2])}")
print(f"Total stops: {len(stops)}")

if stats['top_empty_gaps']:
    print(f"\n=== TOP 3 GAPS ===")
    for i, gap in enumerate(stats['top_empty_gaps'][:3], 1):
        print(f"{i}. {gap['start'][-8:]} -> {gap['end'][-8:]} | gap={gap['gap_seconds']:.1f}s | empty={gap['empty_seconds']:.1f}s | type={gap['type']}")
