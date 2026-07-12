from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
import services.bin_service as bin_srv
from core.security import verify_api_key

router = APIRouter(dependencies=[Depends(verify_api_key)])

@router.get("/api/reports/bins")
def get_bins_summary(start: str, end: str, force_live: bool = False):
    """Calculates volume per bin for a given period."""
    res = bin_srv.get_bins_summary(start, end, force_live=force_live)
    if "error" in res:
        if res["error"] == "Database unavailable":
            raise HTTPException(status_code=503, detail=res["error"])
        raise HTTPException(status_code=400, detail=res["error"])
    return res

@router.get("/api/reports/bins_live")
def get_bins_live():
    """Fetches real-time bin status directly from Tisa's bin_statuses collection."""
    res = bin_srv.get_bins_live()
    return res

@router.get("/api/corte-programa/plan")
def get_program_cut_plan(max_lines: int = 4):
    """Genera un plan recomendado de completación para corte de programa."""
    res = bin_srv.get_program_cut_plan(max_lines)
    if "error" in res:
         raise HTTPException(status_code=500, detail=res["error"])
    return res
