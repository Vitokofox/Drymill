import pymongo
from datetime import datetime, timedelta

def debug_query():
    db = pymongo.MongoClient('192.168.22.10', 27017)['dry_mill']
    
    # 1. Get last piece
    last_p = db.datalogger_products.find().sort('created_at', -1).limit(1).next()
    print(f"LAST PIECE DATE (in DB): {last_p.get('created_at')} (Type: {type(last_p.get('created_at'))})")
    
    # 2. Try counting with exact match
    exact_t = last_p.get('created_at')
    count = db.datalogger_products.count_documents({'created_at': exact_t})
    print(f"Count with exact match: {count}")

    # 3. Check for pieces in the last 12 hours
    twelve_hrs_ago = last_p.get('created_at') - timedelta(hours=12)
    count_12h = db.datalogger_products.count_documents({'created_at': {'$gte': twelve_hrs_ago, '$lte': last_p.get('created_at')}})
    print(f"Count in last 12h relative to last piece: {count_12h}")

if __name__ == "__main__":
    debug_query()
