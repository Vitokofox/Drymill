import pymongo
from datetime import datetime, timedelta

def debug_query():
    # 1. Simulate the exact API date parsing
    start_str = '2026-03-20T08:00'
    end_str = '2026-03-20T12:38'
    
    # Apply the same +3h offset
    s_dt = datetime.fromisoformat(start_str) + timedelta(hours=3)
    e_dt = datetime.fromisoformat(end_str) + timedelta(hours=3)
    
    print(f"QUERY RANGE (UTC): {s_dt} TO {e_dt}")
    
    # 2. Connect and query
    db = pymongo.MongoClient('192.168.22.10', 27017, serverSelectionTimeoutMS=5000)['dry_mill']
    
    query = {"created_at": {"$gte": s_dt, "$lte": e_dt}}
    count = db.datalogger_products.count_documents(query)
    print(f"PIECES FOUND: {count}")

    if count > 0:
        first = db.datalogger_products.find(query).sort("created_at", 1).limit(1).next()
        print(f"FIRST PIECE IN RANGE: {first.get('created_at')}")
    else:
        last_abs = db.datalogger_products.find().sort('created_at', -1).limit(1).next().get('created_at')
        print(f"RANGE EMPTY. ABSOLUTE LAST PIECE IN DB: {last_abs}")

if __name__ == "__main__":
    debug_query()
