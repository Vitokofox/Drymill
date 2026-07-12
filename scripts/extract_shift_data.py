#!/usr/bin/env python3
"""
Extract complete shift data from TISA MongoDB for specific dates.
Exports data for 27-04-2026 and 28-04-2026 (full day, 00:00-23:59).
"""

import pymongo
import json
from datetime import datetime, timedelta
import sys
import os

# Configuration
TISA_HOST = os.getenv("TISA_HOST", "192.168.22.10")
MONGO_PORT = int(os.getenv("MONGO_PORT", 27017))
DB_NAME = "dry_mill"
COLLECTION_NAME = "datalogger_products"
BATCH_SIZE = 1000  # Process documents in batches to avoid memory issues

# Dates to extract
DATES = [
    "2026-04-27",
    "2026-04-28",
]

def get_date_range(date_str: str):
    """Returns start and end timestamps for a given date (00:00 to 23:59:59.999)."""
    dt = datetime.fromisoformat(date_str)
    start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    end = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
    return start, end

def extract_shift_data():
    """Connect to TISA and extract shift data."""
    
    print(f"[INFO] Connecting to TISA MongoDB at {TISA_HOST}:{MONGO_PORT}...")
    print(f"[INFO] Using extended timeouts for slow connections...")
    
    try:
        client = pymongo.MongoClient(
            TISA_HOST,
            MONGO_PORT,
            serverSelectionTimeoutMS=30000,  # 30 seconds
            connectTimeoutMS=30000,  # 30 seconds
            socketTimeoutMS=60000,  # 60 seconds for socket
            maxPoolSize=1,  # Reduce connection pool to avoid bottlenecks
        )
        client.server_info()
        print(f"[SUCCESS] Connected to TISA MongoDB")
    except Exception as e:
        print(f"[ERROR] Could not connect to MongoDB: {e}")
        sys.exit(1)
    
    try:
        db = client[DB_NAME]
        collection = db[COLLECTION_NAME]
        
        # Get collection info
        try:
            doc_count = collection.count_documents({})
            print(f"[INFO] Collection '{COLLECTION_NAME}' has {doc_count:,} documents total")
        except Exception as e:
            print(f"[WARNING] Could not get document count: {e}")
        
        # Extract data for each date
        for date_str in DATES:
            start_ts, end_ts = get_date_range(date_str)
            
            print(f"\n[EXTRACTING] Date: {date_str}")
            print(f"  Range: {start_ts.isoformat()} to {end_ts.isoformat()}")
            
            # Query: find all documents within the date range
            query = {
                "created_at": {
                    "$gte": start_ts,
                    "$lte": end_ts
                }
            }
            
            print(f"  [QUERYING] Finding documents...")
            try:
                cursor = collection.find(query).batch_size(BATCH_SIZE)
                
                # Count without loading all in memory
                count = cursor.count()
                print(f"  Found: {count:,} documents")
                
                if count > 0:
                    # Process in batches
                    documents = []
                    batch_num = 0
                    
                    for batch_num, doc in enumerate(cursor):
                        documents.append(doc)
                        if len(documents) % 1000 == 0:
                            print(f"    Processing... {len(documents):,} documents loaded")
                    
                    print(f"  Loaded: {len(documents):,} documents total")
                    
                    if documents:
                        # Convert ObjectId to string for JSON serialization
                        for doc in documents:
                            if "_id" in doc:
                                doc["_id"] = str(doc["_id"])
                            if "created_at" in doc and isinstance(doc["created_at"], datetime):
                                doc["created_at"] = doc["created_at"].isoformat()
                        
                        # Save to JSON file
                        output_file = os.path.join(
                            os.path.dirname(__file__),
                            f"shift_data_{date_str.replace('-', '')}.json"
                        )
                        
                        print(f"  [SAVING] Writing to {output_file}...")
                        with open(output_file, "w", encoding="utf-8") as f:
                            json.dump(documents, f, indent=2, ensure_ascii=False)
                        
                        file_size_mb = os.path.getsize(output_file) / (1024 * 1024)
                        print(f"  ✓ Saved to: {output_file} ({file_size_mb:.2f} MB)")
                        
                        # Generate summary stats
                        summary = {
                            "date": date_str,
                            "total_documents": len(documents),
                            "date_range": {
                                "start": start_ts.isoformat(),
                                "end": end_ts.isoformat(),
                            }
                        }
                        
                        # Count by status fields if they exist
                        rejected_count = sum(1 for d in documents if d.get("reject") == True)
                        stopped_count = sum(1 for d in documents if d.get("stop") == True)
                        
                        if rejected_count > 0:
                            summary["rejected_count"] = rejected_count
                            summary["rejected_percent"] = round(100 * rejected_count / len(documents), 2)
                        
                        if stopped_count > 0:
                            summary["stopped_count"] = stopped_count
                            summary["stopped_percent"] = round(100 * stopped_count / len(documents), 2)
                        
                        # Sample first and last document to show structure
                        if documents:
                            summary["sample_first"] = documents[0]
                            summary["sample_last"] = documents[-1]
                        
                        # Save summary
                        summary_file = os.path.join(
                            os.path.dirname(__file__),
                            f"shift_summary_{date_str.replace('-', '')}.json"
                        )
                        
                        print(f"  [SAVING] Writing summary...")
                        with open(summary_file, "w", encoding="utf-8") as f:
                            json.dump(summary, f, indent=2, ensure_ascii=False)
                        
                        print(f"  ✓ Summary saved to: {summary_file}")
                    else:
                        print(f"  ✗ No documents loaded for {date_str}")
                else:
                    print(f"  ✗ No documents found for {date_str}")
            
            except Exception as e:
                print(f"  [ERROR] Failed to query {date_str}: {e}")
                continue
        
        print("\n[SUCCESS] Extraction complete!")
        
    except Exception as e:
        print(f"[ERROR] Failed to extract data: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        client.close()

if __name__ == "__main__":
    extract_shift_data()
