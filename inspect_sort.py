import pymongo
from bson import json_util
import json

TISA_HOST = "192.168.22.10"
client = pymongo.MongoClient(TISA_HOST, 27017)
db = client.dry_mill
doc = db.sorts.find_one()
print(json.dumps(doc, default=json_util.default, indent=2))
