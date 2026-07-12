import pymongo
from datetime import datetime, timedelta

TISA_HOST = "192.168.22.10"
MONGO_PORT = 27017

try:
    client = pymongo.MongoClient(TISA_HOST, MONGO_PORT, serverSelectionTimeoutMS=2000)
    db = client.dry_mill
    count = db.datalogger_products.count_documents({"created_at": {"$gte": datetime.now() - timedelta(hours=24)}})
    print(f"Total pieces in last 24h: {count}")
    
    recent = list(db.datalogger_products.find().sort("created_at", -1).limit(5))
    for r in recent:
        print(f"Piece: {r.get('_id')} at {r.get('created_at')} - Reject: {r.get('reject')}")
except Exception as e:
    print(f"Error connecting to MongoDB: {e}")
