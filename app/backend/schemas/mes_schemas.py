from pydantic import BaseModel, Field
from typing import List, Optional

class ShiftStartSchema(BaseModel):
    nombre: str = Field(..., description="Nombre del turno, ej: Turno 1")
    inicio: str = Field(..., description="Hora de inicio (HH:MM)")
    termino: str = Field(..., description="Hora de término (HH:MM)")
    colacion: str = Field(..., description="Hora de colación (HH:MM)")
    supervisor: str = Field(..., description="Nombre del supervisor")
    operador: str = Field(..., description="Nombre del operador")
    jornada: Optional[str] = Field(None, description="Fecha operacional del turno YYYY-MM-DD")
    observaciones_inicio: Optional[str] = Field(None, description="Observaciones iniciales del turno")
    line_fill_green_percent: Optional[float] = 95.0
    line_fill_amber_percent: Optional[float] = 80.0

class ShiftUpdateSchema(BaseModel):
    supervisor: str = Field(..., description="Nombre del supervisor")
    operador: str = Field(..., description="Nombre del operador")
    nombre: Optional[str] = None
    inicio: Optional[str] = None
    termino: Optional[str] = None
    colacion: Optional[str] = None
    jornada: Optional[str] = None
    observaciones_inicio: Optional[str] = None
    observaciones_cierre: Optional[str] = None

class ShiftCloseSchema(BaseModel):
    observaciones_cierre: Optional[str] = Field(None, description="Observaciones al momento del cierre de turno")

class ProgramSegmentItemSchema(BaseModel):
    id: Optional[int] = None
    nombre: str
    inicio: str
    termino: str
    escuadria_cepilladora: str
    escuadria_sorter: str
    activo: Optional[bool] = True

class ProgramSaveSchema(BaseModel):
    items: List[ProgramSegmentItemSchema]
