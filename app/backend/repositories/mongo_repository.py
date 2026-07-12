from typing import List, Dict, Any, Optional
import core.mongo as mongo

def is_db_available() -> bool:
    return mongo.db is not None

def get_demo_mode() -> bool:
    return mongo.DEMO_MODE

def find_one_datalogger_product(query: Optional[Dict[str, Any]] = None, sort: Optional[List[tuple]] = None) -> Optional[Dict[str, Any]]:
    if mongo.db is None:
        return None
    if query is None:
        query = {}
    
    if sort:
        return mongo.db.datalogger_products.find_one(query, sort=sort)
    return mongo.db.datalogger_products.find_one(query)

def find_datalogger_products(
    query: Dict[str, Any],
    projection: Optional[Dict[str, Any]] = None,
    sort: Optional[List[tuple]] = None,
    limit: Optional[int] = None,
    batch_size: Optional[int] = None
) -> List[Dict[str, Any]]:
    if mongo.db is None:
        return []
    
    cursor = mongo.db.datalogger_products.find(query, projection)
    if sort:
        cursor = cursor.sort(sort)
    if limit:
        cursor = cursor.limit(limit)
    if batch_size:
        cursor = cursor.batch_size(batch_size)
        
    return list(cursor)

def count_datalogger_products(query: Dict[str, Any]) -> int:
    if mongo.db is None:
        return 0
    return mongo.db.datalogger_products.count_documents(query)

def get_all_products() -> List[Dict[str, Any]]:
    if mongo.db is None:
        return []
    return list(mongo.db.products.find())

def get_all_sorts() -> List[Dict[str, Any]]:
    if mongo.db is None:
        return []
    return list(mongo.db.sorts.find())

def get_products_for_menu() -> List[Dict[str, Any]]:
    if mongo.db is None:
        return []
    return list(
        mongo.db.products.find(
            {},
            {"_id": 1, "name": 1, "thickness_nominal": 1, "width_nominal": 1}
        )
    )

def get_pieces_timestamps(start_utc, end_utc) -> Optional[List[Any]]:
    if mongo.db is None:
        return None
    try:
        from datetime import datetime
        cursor_docs = mongo.db.datalogger_products.find(
            {
                "created_at": {"$gte": start_utc, "$lt": end_utc},
                "reject": {"$ne": True},
                "stop": {"$ne": True},
            },
            {"_id": 0, "created_at": 1}
        ).sort("created_at", 1)
        return [doc.get("created_at") for doc in cursor_docs if isinstance(doc.get("created_at"), datetime)]
    except Exception:
        return None

