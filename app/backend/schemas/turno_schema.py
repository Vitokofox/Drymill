from pydantic import BaseModel, Field
from datetime import datetime, date
from typing import Optional

class TurnoCreateSchema(BaseModel):
    fecha_turno: date = Field(..., description="Fecha del turno (YYYY-MM-DD)")
    turno: str = Field(..., description="Turno (T1 o T2)")
    jornada: str = Field(..., description="Jornada (DIA o NOCHE)")
    id_supervisor: Optional[str] = Field(None, description="UUID del supervisor")
    id_operador: Optional[str] = Field(None, description="UUID del operador")
    hora_inicio: datetime = Field(..., description="Hora de inicio del turno (ISO 8601)")
    hora_fin: datetime = Field(..., description="Hora de término del turno (ISO 8601)")
    hora_colacion: Optional[str] = Field(None, description="Hora de colación (HH:MM:SS o HH:MM)")
    estado: Optional[str] = Field("BORRADOR", description="Estado del turno (BORRADOR, ACTIVO, CERRADO, ARCHIVADO)")
    observaciones: Optional[str] = Field(None, description="Observaciones del turno")
    creado_por: Optional[str] = Field(None, description="Usuario creador")
    actualizado_por: Optional[str] = Field(None, description="Usuario actualizador")

class TurnoUpdateSchema(BaseModel):
    fecha_turno: Optional[date] = None
    turno: Optional[str] = None
    jornada: Optional[str] = None
    id_supervisor: Optional[str] = None
    id_operador: Optional[str] = None
    hora_inicio: Optional[datetime] = None
    hora_fin: Optional[datetime] = None
    hora_colacion: Optional[str] = None
    estado: Optional[str] = None
    observaciones: Optional[str] = None
    actualizado_por: Optional[str] = None

class TurnoCloseSchema(BaseModel):
    hora_fin: Optional[datetime] = Field(None, description="Hora de término real")
    observaciones: Optional[str] = Field(None, description="Observaciones de cierre")
