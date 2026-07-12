import pymongo
from datetime import datetime

def check_dates():
    db = pymongo.MongoClient('192.168.22.10', 27017)['dry_mill']
    print("Last 5 pieces:")
    for d in db.datalogger_products.find().sort('_id', -1).limit(5):
        print(f"[{d.get('created_at')}] ID: {d.get('_id')} type(created_at): {type(d.get('created_at'))}")

    print("\nLast 5 turns:")
    for t in db.turns.find().sort('_id', -1).limit(5):
        print(f"[{t.get('start')} TO {t.get('end')}] Turn: {t.get('turn')}")

if __name__ == "__main__":
    check_dates()
