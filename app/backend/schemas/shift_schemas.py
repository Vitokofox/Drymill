from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional

class ShiftArchiveSchema(BaseModel):
    shiftSignature: Optional[str] = None
    shift: Optional[Dict[str, Any]] = None
    rows: Optional[List[Dict[str, Any]]] = None
    activeProgram: Optional[Dict[str, Any]] = None
    draftProgram: Optional[Dict[str, Any]] = None
    programPieceTotals: Optional[Dict[str, Any]] = None
    programRuntimeMetrics: Optional[Dict[str, Any]] = None
    programCounter: Optional[Any] = None
    source: Optional[str] = "frontend_auto_reset"
