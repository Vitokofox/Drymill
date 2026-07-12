from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any

class PieceCountBatchSchema(BaseModel):
    start: str = Field(..., description="Start date (ISO format or YYYY-MM-DD)")
    end: str = Field(..., description="End date (ISO format or YYYY-MM-DD)")
    reject: Optional[bool] = Field(None, description="Filter rejects if True, accepts if False, none if all")

class ReportSummaryItemSchema(BaseModel):
    name: str
    escuadria: str
    total_pieces: int
    rejected_pieces: int
    reject_rate: float
    nominal_volume_m3: float
    effective_volume_m3: float

class ReportsSummaryResponseSchema(BaseModel):
    status: str
    start: str
    end: str
    total_pieces: int
    total_rejected: int
    overall_reject_rate: float
    total_nominal_volume_m3: float
    total_effective_volume_m3: float
    items: List[ReportSummaryItemSchema]
