import pymongo
import json

def explore_mongo():
    target = "192.168.22.10"
    print(f"Connecting to MongoDB on {target}:27017...")
    try:
        client = pymongo.MongoClient(target, port=27017, serverSelectionTimeoutMS=5000)
        # Attempt to list databases
        dbs = client.list_database_names()
        print(f"Found {len(dbs)} databases: {dbs}")
        
        info = {}
        for db_name in dbs:
            if db_name in ['admin', 'local', 'config']: continue
            db = client[db_name]
            cols = db.list_collection_names()
            info[db_name] = cols
            print(f"  - Database '{db_name}': {len(cols)} collections")
        
        with open('tisa_db_info.json', 'w') as f:
            json.dump(info, f, indent=4)
        print("\nKnowledge base written to tisa_db_info.json")
    except Exception as e:
        print(f"Error connecting to MongoDB: {e}")

if __name__ == "__main__":
    explore_mongo()
