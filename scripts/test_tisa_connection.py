#!/usr/bin/env python3
"""
Query helper: Direct MongoDB connection with better diagnostics.
Tests different approaches to extract shift data.
"""

import pymongo
from datetime import datetime
import os

TISA_HOST = "192.168.22.10"
MONGO_PORT = 27017

def test_connection():
    """Test basic connection and get database info."""
    print(f"[TEST] Connecting to {TISA_HOST}:{MONGO_PORT}...")
    
    try:
        client = pymongo.MongoClient(
            TISA_HOST,
            MONGO_PORT,
            serverSelectionTimeoutMS=30000,
            connectTimeoutMS=30000,
            socketTimeoutMS=120000,
            maxPoolSize=1,
        )
        
        # Test connection
        info = client.server_info()
        print(f"[OK] Server info: {info.get('version')}")
        
        # Get database
        db = client["dry_mill"]
        print(f"[OK] Connected to database 'dry_mill'")
        
        # List collections
        collections = db.list_collection_names()
        print(f"[OK] Collections: {', '.join(collections[:10])}")
        
        # Check datalogger_products collection
        if "datalogger_products" in collections:
            coll = db["datalogger_products"]
            
            # Get stats WITHOUT loading all documents
            print(f"\n[STATS] datalogger_products:")
            
            # Try count with limit
            print(f"  [TEST] Getting document count (this may timeout)...")
            
            # Instead, get first and last document timestamps
            first = coll.find_one({}, sort=[("created_at", 1)])
            if first:
                first_time = first.get("created_at")
                print(f"  ✓ First document: {first_time}")
            
            last = coll.find_one({}, sort=[("created_at", -1)])
            if last:
                last_time = last.get("created_at")
                print(f"  ✓ Last document: {last_time}")
            
            # Try to find documents for specific dates with limit
            print(f"\n[SAMPLE] 27-04-2026 documents:")
            start_27 = datetime(2026, 4, 27, 0, 0, 0)
            end_27 = datetime(2026, 4, 27, 23, 59, 59)
            
            query_27 = {"created_at": {"$gte": start_27, "$lte": end_27}}
            sample_27 = list(coll.find(query_27).limit(1))
            if sample_27:
                doc = sample_27[0]
                doc["_id"] = str(doc["_id"])
                print(f"  ✓ Found {len(sample_27)} docs (sample)")
                print(f"    Sample keys: {list(doc.keys())}")
            else:
                print(f"  ✗ No documents found for 27-04-2026")
            
            # Same for 28-04-2026
            print(f"\n[SAMPLE] 28-04-2026 documents:")
            start_28 = datetime(2026, 4, 28, 0, 0, 0)
            end_28 = datetime(2026, 4, 28, 23, 59, 59)
            
            query_28 = {"created_at": {"$gte": start_28, "$lte": end_28}}
            sample_28 = list(coll.find(query_28).limit(1))
            if sample_28:
                print(f"  ✓ Found {len(sample_28)} docs (sample)")
            else:
                print(f"  ✗ No documents found for 28-04-2026")
        
        client.close()
        
    except Exception as e:
        print(f"[ERROR] {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_connection()
