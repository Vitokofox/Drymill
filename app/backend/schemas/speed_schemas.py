from pydantic import BaseModel
from typing import List, Dict, Any, Optional

class SpeedBucketItemSchema(BaseModel):
    bucket_start: str
    bucket_end: str
    label: str
    program_id: Optional[Any] = None
    program_name: Optional[str] = None
    escuadria_cepilladora: Optional[str] = None
    escuadria_sorter: Optional[str] = None
    real_lpm_base: float
    real_lpm: float
    potential_lpm: float
    cumplimiento_percent: float
    pieces_count: int
    feed_missing_pieces: float
    expected_pieces: float
    bmw_pieces_count: int = 0
    bmr_pieces_count: int = 0
    lug_fill_percent: float = 0.0
    mongo_pieces_count: int = 0
    top_product_id: Optional[str] = None
    top_product_name: Optional[str] = None
    speed_programmed: Optional[float] = 0.0

class SpeedSummarySchema(BaseModel):
    real_lpm_avg: float
    potential_lpm_avg: float
    speed_programmed_avg: Optional[float] = 0.0
    cumplimiento_percent: float
    pieces_total: int
    expected_total: float
    bmw_pieces_total: int = 0
    bmr_pieces_total: int = 0
    lug_fill_percent: float = 0.0
    top_product_id: Optional[str] = None
    top_product_name: Optional[str] = None

class GlobalSummarySchema(BaseModel):
    potencial_global_lpm: float
    velocidad_real_global_lpm: float
    cumplimiento_velocidad_global_percent: float
    disponibilidad_global_percent: float
    lugs_total_global: int
    lugs_llenos_global: int
    lugs_vacios_global: int
    cumplimiento_lugs_global_percent: float
    minutos_maquina_base_global: int
    minutos_operativo_global: int
    minutos_detenido_global: int

class SpeedProductMixItemSchema(BaseModel):
    product_id: str
    product_name: str
    pieces_count: int
    share_percent: float

class LugCounterSummarySchema(BaseModel):
    source: str
    snapshots_count: int

class SpeedShiftInfoSchema(BaseModel):
    name: Optional[str] = None
    start: str
    end: str
    effective_end: str

class SpeedShiftSeriesResponseSchema(BaseModel):
    status: str
    bucket_minutes: int
    shift: SpeedShiftInfoSchema
    summary: SpeedSummarySchema
    global_summary: Optional[GlobalSummarySchema] = None
    programas_kpis: Optional[List[Dict[str, Any]]] = None
    items: List[SpeedBucketItemSchema]
    product_mix: List[SpeedProductMixItemSchema] = []
    lug_counter: LugCounterSummarySchema
    degraded_mode: bool
