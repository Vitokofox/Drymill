import pymongo
from bson import ObjectId

def debug_ids():
    client = pymongo.MongoClient('192.168.22.10', 27017)
    db = client['dry_mill']
    
    # 1. Sample production log (datalogger_products)
    sample_piece = db.datalogger_products.find_one()
    pid = sample_piece.get('product_id')
    print(f"Sample Piece ID in datalogger_products: {sample_piece.get('_id')}")
    print(f"Product ID pointed to: {pid} (Type: {type(pid)})")
    
    # 2. Search in products
    matching_product = db.products.find_one({"_id": pid})
    if matching_product:
        print(f"Matching Product found in 'products': {matching_product.get('name')}")
    else:
        print("Matching Product NOT FOUND in 'products' collection.")
        # Check if pid exists at all in the system
        all_ids = [str(x['_id']) for x in db.products.find()]
        print(f"Total products in 'products': {len(all_ids)}")
        if str(pid) in all_ids:
            print("The ID exists in the list (string match), but query failed? (Check ObjectID/String)")
        else:
            print("The ID does NOT exist in the 'products' list at all.")

if __name__ == "__main__":
    debug_ids()
