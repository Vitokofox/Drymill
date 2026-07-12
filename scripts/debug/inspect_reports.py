import pymongo
import json
from bson import ObjectId
from datetime import datetime

class MongoEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, ObjectId): return str(obj)
        if isinstance(obj, datetime): return obj.isoformat()
        return str(obj)

def inspect():
    db = pymongo.MongoClient('192.168.22.10', 27017)['dry_mill']
    
    # Check turns
    print("--- TURNS SAMPLE ---")
    doc = db.turns.find().sort('_id', -1).limit(1).next()
    print(json.dumps(doc, cls=MongoEncoder, indent=2))
    
    # Check query_reports
    print("\n--- QUERY_REPORTS SAMPLE ---")
    doc = db.query_reports.find_one()
    print(json.dumps(doc, cls=MongoEncoder, indent=2))

if __name__ == "__main__":
    inspect()
