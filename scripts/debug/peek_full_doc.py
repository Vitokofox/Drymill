import pymongo
import json
from bson import ObjectId
from datetime import datetime

class JSONEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, ObjectId): return str(o)
        if isinstance(o, datetime): return o.isoformat()
        return super(JSONEncoder, self).default(o)

def peek_full_doc():
    client = pymongo.MongoClient('192.168.22.10', 27017)
    db = client['dry_mill']
    
    # 1. Peek datalogger_products
    doc = db.datalogger_products.find_one()
    print("--- datalogger_products SAMPLE ---")
    print(json.dumps(doc, cls=JSONEncoder, indent=2))
    
    # 2. Peek products
    prod = db.products.find_one()
    print("\n--- products SAMPLE ---")
    print(json.dumps(prod, cls=JSONEncoder, indent=2))

if __name__ == "__main__":
    peek_full_doc()
