from pydantic import BaseModel, Field

class CascadeRequest(BaseModel):
    source_grade: str
    source_length: int
    target_grade: str
    target_length: int
