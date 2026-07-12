#!/usr/bin/env python3
"""
Extract shift data from TISA using MongoDB aggregation (efficient).
"""

import pymongo
from bson import ObjectId
import json
from datetime import datetime
import os

TISA_HOST = "192.168.22.10"
MONGO_PORT = 27017
DB_NAME = "dry_mill"

def convert_mongo_to_json(obj):
    """Recursively convert MongoDB objects to JSON-serializable types."""
    if isinstance(obj, ObjectId):
        return str(obj)
    elif isinstance(obj, datetime):
        return obj.isoformat()
    elif isinstance(obj, dict):
        return {k: convert_mongo_to_json(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [convert_mongo_to_json(item) for item in obj]
    else:
        return obj

def extract_shift_detailed():
    """Extract detailed data for specific dates."""
    
    print(f"[CONNECTING] to {TISA_HOST}:{MONGO_PORT}...")
    
    client = pymongo.MongoClient(
        TISA_HOST,
        MONGO_PORT,
        serverSelectionTimeoutMS=30000,
        connectTimeoutMS=30000,
        socketTimeoutMS=120000,
        maxPoolSize=1,
    )
    
    try:
        db = client[DB_NAME]
        coll = db["datalogger_products"]
        
        print("[CONNECTED] Successfully connected to TISA")
        
        dates = ["2026-04-27", "2026-04-28"]
        
        for date_str in dates:
            print(f"\n[EXTRACTING] {date_str}")
            
            start_dt = datetime.fromisoformat(f"{date_str} 00:00:00")
            end_dt = datetime.fromisoformat(f"{date_str} 23:59:59.999999")
            
            # Query documents
            query = {
                "created_at": {
                    "$gte": start_dt,
                    "$lte": end_dt
                }
            }
            
            print(f"  [QUERYING] {start_dt.isoformat()} to {end_dt.isoformat()}")
            
            # Use aggregation to process efficiently
            pipeline = [
                {
                    "$match": query
                }
            ]
            
            cursor = coll.aggregate(pipeline, maxTimeMS=300000, allowDiskUse=True)
            results = []
            for i, doc in enumerate(cursor):
                # Convert MongoDB objects
                doc = convert_mongo_to_json(doc)
                results.append(doc)
                if (i + 1) % 10000 == 0:
                    print(f"    Processed {i + 1:,} documents...")
            
            print(f"  [FOUND] {len(results):,} documents")
            
            if results:
                # Save data
                output_file = os.path.join(
                    os.path.dirname(__file__),
                    f"shift_data_{date_str.replace('-', '')}.json"
                )
                
                print(f"  [SAVING] Writing {output_file}...")
                with open(output_file, "w", encoding="utf-8") as f:
                    json.dump(results, f, indent=2, ensure_ascii=False)
                
                file_size = os.path.getsize(output_file) / (1024 * 1024)
                print(f"  ✓ Saved: {file_size:.2f} MB")
                
                # Generate summary
                summary = {
                    "date": date_str,
                    "total_documents": len(results),
                    "statistics": {
                        "rejected": sum(1 for d in results if d.get("reject")),
                        "stopped": sum(1 for d in results if d.get("stop")),
                        "evacuated": sum(1 for d in results if d.get("evacuate")),
                        "slashed": sum(1 for d in results if d.get("slash")),
                    }
                }
                
                if len(results) > 0:
                    summary["statistics"]["reject_percent"] = round(
                        100 * summary["statistics"]["rejected"] / len(results), 2
                    )
                    summary["statistics"]["stop_percent"] = round(
                        100 * summary["statistics"]["stopped"] / len(results), 2
                    )
                
                summary_file = os.path.join(
                    os.path.dirname(__file__),
                    f"shift_summary_{date_str.replace('-', '')}.json"
                )
                
                print(f"  [SAVING] Writing summary...")
                with open(summary_file, "w", encoding="utf-8") as f:
                    json.dump(summary, f, indent=2, ensure_ascii=False)
                
                print(f"  ✓ Summary saved")
        
        print("\n[SUCCESS] Extraction complete!")
        
    except Exception as e:
        print(f"[ERROR] {e}")
        import traceback
        traceback.print_exc()
    finally:
        client.close()

if __name__ == "__main__":
    extract_shift_detailed()
