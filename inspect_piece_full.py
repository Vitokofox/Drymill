import pymongo
from bson import json_util
import json

client = pymongo.MongoClient('192.168.22.10', 27017)
db = client.dry_mill
doc = db.datalogger_products.find_one()
with open('piece_debug.json', 'w') as f:
    json.dump(doc, f, default=json_util.default, indent=2)
