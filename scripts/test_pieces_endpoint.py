#!/usr/bin/env python3
"""Test nuevo endpoint /api/pieces/count-period"""

import pymongo
from datetime import datetime, timedelta

TISA_HOST = "192.168.22.10"
MONGO_PORT = 27017

# Simular la consulta del endpoint
def test_pieces_count_period():
    print("[TEST] /api/pieces/count-period endpoint")
    
    client = pymongo.MongoClient(
        TISA_HOST,
        MONGO_PORT,
        serverSelectionTimeoutMS=30000,
        connectTimeoutMS=30000,
        socketTimeoutMS=120000,
        maxPoolSize=1,
    )
    
    try:
        db = client["dry_mill"]
        
        # Test período hoy: 08:00-09:00
        now = datetime.now()
        start_dt = now.replace(hour=8, minute=0, second=0, microsecond=0)
        end_dt = now.replace(hour=9, minute=0, second=0, microsecond=0)
        
        print(f"\n[QUERY] Período: {start_dt.isoformat()} a {end_dt.isoformat()}")
        
        query = {
            "created_at": {
                "$gte": start_dt,
                "$lte": end_dt
            }
        }
        
        count = db.datalogger_products.count_documents(query)
        rejected = db.datalogger_products.count_documents({**query, "reject": True})
        stopped = db.datalogger_products.count_documents({**query, "stop": True})
        evacuated = db.datalogger_products.count_documents({**query, "evacuate": True})
        
        minutes_elapsed = (end_dt - start_dt).total_seconds() / 60.0
        ppm_real = count / minutes_elapsed if minutes_elapsed > 0 else 0.0
        
        response = {
            "status": "ok",
            "start": start_dt.isoformat(),
            "end": end_dt.isoformat(),
            "pieces_count": count,
            "rejected_count": rejected,
            "stopped_count": stopped,
            "evacuated_count": evacuated,
            "minutes_elapsed": round(minutes_elapsed, 2),
            "ppm_real": round(ppm_real, 2),
            "reject_percent": round(100 * rejected / count, 2) if count > 0 else 0.0,
        }
        
        print(f"[RESULT]")
        for k, v in response.items():
            print(f"  {k}: {v}")
        
        # Test período anterior: 14:00-15:45
        start_dt2 = now.replace(hour=14, minute=0, second=0, microsecond=0)
        end_dt2 = now.replace(hour=15, minute=45, second=0, microsecond=0)
        
        print(f"\n[QUERY] Período: {start_dt2.isoformat()} a {end_dt2.isoformat()}")
        
        query2 = {
            "created_at": {
                "$gte": start_dt2,
                "$lte": end_dt2
            }
        }
        
        count2 = db.datalogger_products.count_documents(query2)
        minutes_elapsed2 = (end_dt2 - start_dt2).total_seconds() / 60.0
        ppm_real2 = count2 / minutes_elapsed2 if minutes_elapsed2 > 0 else 0.0
        
        print(f"[RESULT]")
        print(f"  Piezas: {count2}")
        print(f"  Minutos: {round(minutes_elapsed2, 2)}")
        print(f"  PPM Real: {round(ppm_real2, 2)}")
        
    finally:
        client.close()

if __name__ == "__main__":
    test_pieces_count_period()
