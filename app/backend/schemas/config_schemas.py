from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional

class StaffAddRemoveSchema(BaseModel):
    role: str = Field(..., description="Must be 'supervisor' or 'operador'")
    name: str = Field(..., description="Name of the employee")

class StaffUpdateSchema(BaseModel):
    role: str = Field(..., description="Must be 'supervisor' or 'operador'")
    old_name: str = Field(..., description="Original name")
    new_name: str = Field(..., description="New name")

class ShiftConfigSchema(BaseModel):
    jornada: Optional[str] = None
    nombre: str
    inicio: str
    termino: str
    colacion: str
    supervisor: Optional[str] = None
    operador: Optional[str] = None
    line_fill_green_percent: Optional[float] = 95.0
    line_fill_amber_percent: Optional[float] = 80.0

class ShiftPresetItemSchema(BaseModel):
    nombre: str
    inicio: str
    termino: str
    colacion: str
    line_fill_green_percent: Optional[float] = 95.0
    line_fill_amber_percent: Optional[float] = 80.0

class MachineKpiItemSchema(BaseModel):
    name: str
    share_percent: float
    default_program: str
    input_escuadria: str
    output_escuadria: str

class KpiModelSchema(BaseModel):
    lug_loader_lpm: float
    machines: List[MachineKpiItemSchema]
    programs_by_machine: Dict[str, str]
    product_potential_lpm: Dict[str, float]

class ConsumoProgramItemSchema(BaseModel):
    id: Optional[str] = None
    nombre: str
    inicio: str
    termino: str
    escuadria_cepilladora: str
    escuadria_sorter: str
    activo: bool = True

class ConsumoProgramSchema(BaseModel):
    version: int = 1
    machine_shares: Dict[str, float]
    items: List[ConsumoProgramItemSchema]
    shift_signature: Optional[str] = None
    shift_date: Optional[str] = None
    shift_name: Optional[str] = None
    updated_at: Optional[str] = None

class PostgresSupervisorSchema(BaseModel):
    nombre: str = Field(..., description="Nombre del supervisor")

class PostgresOperadorSchema(BaseModel):
    nombre: str = Field(..., description="Nombre del operador")

class PostgresProductoSchema(BaseModel):
    nombre: str = Field(..., description="Nombre del producto")
    mercado: str = Field(..., description="Mercado del producto")
    linea: str = Field(..., description="Línea del producto ('CEPILLADORA', 'SORTER', 'AMBAS')")

class PostgresEscuadriaSchema(BaseModel):
    codigo: str = Field(..., description="Código de la escuadria")
    espesor_mm: Optional[float] = Field(None, description="Espesor en milímetros")
    ancho_mm: Optional[float] = Field(None, description="Ancho en milímetros")
    potencial_lpm: float = Field(..., description="Velocidad potencial en piezas/minuto")
