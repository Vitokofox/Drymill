import pymongo
import json
from bson import json_util

TISA_HOST = "192.168.22.10"
MONGO_PORT = 27017

client = pymongo.MongoClient(TISA_HOST, MONGO_PORT)
db = client.dry_mill
doc = db.datalogger_products.find_one()
print(json.dumps(doc, default=json_util.default, indent=2))
