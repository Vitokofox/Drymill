import pymongo
from datetime import datetime

def test_write_access():
    target = "192.168.22.10"
    db_name = "dry_mill"
    test_coll_name = "antigravity_test"
    
    print(f"Checking access for queries and modifications on {target}/{db_name}...")
    
    try:
        client = pymongo.MongoClient(target, port=27017, serverSelectionTimeoutMS=5000)
        db = client[db_name]
        
        # 1. Test Query (Read)
        count = db.products.count_documents({}) if hasattr(db.products, 'count_documents') else db.products.count()
        print(f"[READ] Success: Found {count} documents in 'products'")
        
        # 2. Test Insert (Modification)
        test_doc = {
            "test_run": "capability_check",
            "timestamp": datetime.now().isoformat(),
            "note": "Performing system diagnostics for Drymill 2.0"
        }
        print(f"[WRITE] Attempting insert into '{test_coll_name}'...")
        insert_res = db[test_coll_name].insert_one(test_doc)
        doc_id = insert_res.inserted_id
        print(f"[WRITE] Success: Inserted document with ID {doc_id}")
        
        # 3. Test Update (Modification)
        print(f"[UPDATE] Attempting update on document {doc_id}...")
        db[test_coll_name].update_one({"_id": doc_id}, {"$set": {"status": "verified"}})
        updated_doc = db[test_coll_name].find_one({"_id": doc_id})
        print(f"[UPDATE] Success: Document status is now '{updated_doc.get('status')}'")
        
        # 4. Test Delete (Clean up)
        print(f"[DELETE] Attempting to delete test document...")
        db[test_coll_name].delete_one({"_id": doc_id})
        # Check if collection is empty now, maybe remove collection
        if db[test_coll_name].count_documents({}) == 0:
            db[test_coll_name].drop()
            print("[DELETE] Success: Cleaned up and dropped test collection.")
        
        print("\nCONCLUSION: Tienes acceso total (LECTURA y ESCRITURA) sin autenticación en la base de datos 'dry_mill'.")

    except Exception as e:
        print(f"\nCONCLUSION: Se han encontrado restricciones o errores:\n{e}")

if __name__ == "__main__":
    test_write_access()
