import pymongo
from bson import json_util
import json

TISA_HOST = "192.168.22.10"
client = pymongo.MongoClient(TISA_HOST, 27017)
db = client.dry_mill
doc = db.datalogger_products.find_one()
for k, v in doc.items():
    print(f"Key: {k} -> Type: {type(v)}")
    if k == 'length':
        print(f"   Value: {v}")
    if isinstance(v, dict):
        print(f"   Subkeys: {list(v.keys())}")
