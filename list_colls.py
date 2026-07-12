import pymongo
import json
import bson.json_util
client = pymongo.MongoClient('192.168.22.10', serverSelectionTimeoutMS=2000)
db = client.dry_mill
data = {"bin_statuses": list(db.bin_statuses.find().limit(5))}
with open("bin_statuses.json", "w") as f:
    f.write(bson.json_util.dumps(data, indent=2))
