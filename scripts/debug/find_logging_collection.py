import pymongo

def find_logging_collection():
    client = pymongo.MongoClient("192.168.22.10", 27017)
    db = client["dry_mill"]
    
    print("Searching for a collection that logs production (with dates)...")
    for col_name in db.list_collection_names():
        doc = db[col_name].find_one()
        if not doc: continue
        
        # Look for date-related keys
        date_keys = [k for k in doc.keys() if any(x in k.lower() for x in ['date', 'time', 'created_at', 'timestamp'])]
        if date_keys:
            print(f"Collection: '{col_name}' | Date keys: {date_keys}")
            print(f"  Example: {doc.get(date_keys[0])} ({type(doc.get(date_keys[0]))})")

if __name__ == "__main__":
    find_logging_collection()
