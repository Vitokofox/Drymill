import pymongo
from datetime import datetime, timedelta
from bson import json_util
import json

client = pymongo.MongoClient('192.168.22.10', 27017)
db = client.dry_mill
doc = db.datalogger_products.find().sort("created_at", -1).limit(1).next()
with open('piece_recent.json', 'w') as f:
    json.dump(doc, f, default=json_util.default, indent=2)
