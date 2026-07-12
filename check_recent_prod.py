import pymongo
from datetime import datetime

def check_recent():
    db = pymongo.MongoClient('192.168.22.10', 27017, serverSelectionTimeoutMS=5000)['dry_mill']
    print(f"Checking for recent production on {datetime.now()}...")
    cursor = db.datalogger_products.find().sort('_id', -1).limit(5)
    for doc in cursor:
        print(f"[{doc.get('created_at')}] ID: {doc.get('_id')} - Bin: {doc.get('bin_id')}")

if __name__ == "__main__":
    check_recent()
 Riverside CA
