from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List, Literal

class ProgramaMaquinaSchema(BaseModel):
    maquina: Literal["CEPILLADORA", "SORTER"] = Field(..., description="Nombre de la máquina: CEPILLADORA o SORTER")
    escuadria_id: str = Field(..., description="UUID de la escuadría")
    producto_id: str = Field(..., description="UUID del producto")

class ProgramaCreateSchema(BaseModel):
    id_turno: str = Field(..., description="UUID del turno al que pertenece el programa")
    orden_programa: int = Field(..., description="Orden secuencial del programa dentro del turno")
    hora_inicio: Optional[datetime] = Field(None, description="Hora de inicio del programa (ISO 8601)")
    hora_fin: Optional[datetime] = Field(None, description="Hora de término del programa (ISO 8601)")
    hora_colacion: Optional[str] = Field(None, description="Hora de colación (HH:MM:SS o HH:MM)")
    estado: Optional[str] = Field("BORRADOR", description="Estado del programa (BORRADOR, ACTIVO, CERRADO, ANULADO)")
    observaciones: Optional[str] = Field(None, description="Observaciones del programa")
    creado_por: Optional[str] = Field(None, description="Usuario creador")
    actualizado_por: Optional[str] = Field(None, description="Usuario actualizador")
    maquinas: List[ProgramaMaquinaSchema] = Field(
        ..., description="Lista de exactamente dos máquinas: una CEPILLADORA y una SORTER"
    )

class ProgramaUpdateSchema(BaseModel):
    id_turno: Optional[str] = None
    orden_programa: Optional[int] = None
    hora_inicio: Optional[datetime] = None
    hora_fin: Optional[datetime] = None
    hora_colacion: Optional[str] = None
    estado: Optional[str] = None
    observaciones: Optional[str] = None
    actualizado_por: Optional[str] = None
    maquinas: Optional[List[ProgramaMaquinaSchema]] = None

class ProgramaCloseSchema(BaseModel):
    hora_fin: Optional[datetime] = Field(None, description="Hora de término real de programa (ISO 8601)")
