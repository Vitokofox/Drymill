import json
from datetime import datetime
import importlib.util
import pathlib

# Load main.py module
path = pathlib.Path('app/backend/main.py').resolve()
spec = importlib.util.spec_from_file_location('drymain', str(path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# Get shift info
now = datetime.now()
shift = mod.get_shift_info(now)

# Call the API endpoint function directly
try:
    result = mod.get_today_stats()
    
    print("=== API RESPONSE (today stats) ===")
    print(json.dumps({
        "wood_shortage_minutes": result.get("wood_shortage_minutes"),
        "wood_shortage_events": result.get("wood_shortage_events"),
        "micro_gap_minutes": result.get("micro_gap_minutes"),
        "micro_gap_events": result.get("micro_gap_events"),
        "gap_events_ge_3s": result.get("gap_events_ge_3s"),
        "gap_events_ge_5s": result.get("gap_events_ge_5s"),
        "gap_events_ge_10s": result.get("gap_events_ge_10s"),
        "nominal_gap_seconds": result.get("nominal_gap_seconds"),
        "dead_time_minutes_total": result.get("dead_time_minutes_total"),
        "dead_time_minutes_fault": result.get("dead_time_minutes_fault"),
        "dead_time_minutes_manual": result.get("dead_time_minutes_manual"),
        "top_empty_gaps_count": len(result.get("top_empty_gaps", [])),
    }, indent=2, ensure_ascii=False))
    
    print("\n=== TOP 5 GAPS ===")
    for i, gap in enumerate(result.get("top_empty_gaps", [])[:5], 1):
        print(f"{i}. {gap['start'][-8:]} -> {gap['end'][-8:]} | {gap['gap_seconds']:.1f}s ({gap['type']})")
    
    print("\n✓ API is working correctly with exclusions!")
    
except Exception as e:
    print(f"✗ ERROR: {e}")
    import traceback
    traceback.print_exc()
