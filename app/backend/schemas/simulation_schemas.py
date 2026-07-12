from pydantic import BaseModel
from typing import Optional, List, Dict, Any

class OfflineSimPulseSchema(BaseModel):
    stats: Optional[Dict[str, Any]] = None
    bins_live: Optional[Dict[str, Any]] = None
    packages_history: Optional[Dict[str, Any]] = None
    piece_event: Optional[Dict[str, Any]] = None
    recent_pieces: Optional[List[Dict[str, Any]]] = None
