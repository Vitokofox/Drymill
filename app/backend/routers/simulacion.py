import json
from datetime import datetime
from fastapi import APIRouter, Request, Depends, HTTPException, status
from fastapi.responses import JSONResponse
import services.simulation_service as sim_srv
import routers.websocket as ws_router
from core.security import verify_api_key
from schemas.simulation_schemas import OfflineSimPulseSchema

router = APIRouter(dependencies=[Depends(verify_api_key)])

@router.get("/api/sim/offline/state")
def get_offline_sim_state():
    snapshot = sim_srv.get_offline_sim_snapshot()
    return JSONResponse(content=snapshot)

@router.post("/api/sim/offline/reset")
async def reset_offline_sim_state(request: Request):
    try:
        payload = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    except Exception:
        payload = {}
    
    seed = payload if isinstance(payload, dict) else {}
    sim_srv.reset_offline_sim_state()
    if seed:
        sim_srv.merge_offline_sim_state(seed)
    return JSONResponse(content={"status": "ok", "mode": "offline_reset"})

@router.post("/api/sim/offline/pulse")
async def offline_sim_pulse(pulse: OfflineSimPulseSchema):
    payload = pulse.dict(exclude_unset=True)
    snapshot = sim_srv.merge_offline_sim_state(payload)
    
    piece_event = payload.get("piece_event")
    if piece_event is not None:
        if "created_at" not in piece_event:
            piece_event["created_at"] = datetime.now().isoformat()
        if "display_name" not in piece_event:
            product = piece_event.get("product") or {}
            length_obj = piece_event.get("length") or {}
            pname = product.get("name") or piece_event.get("name")
            lname = length_obj.get("name") or length_obj.get("nominal") or length_obj.get("value")
            if pname and lname:
                piece_event["display_name"] = f"{pname} {lname}"
            elif pname:
                piece_event["display_name"] = str(pname)
        
        realtime_payload = json.dumps(
            {"type": "piece_update", "data": piece_event},
            cls=ws_router.BsonEncoder
        )
        ws_router.broadcast_from_thread(realtime_payload)

    return JSONResponse(content={
        "status": "ok",
        "updated_at": (snapshot.get("meta") or {}).get("updated_at"),
        "pulse_count": (snapshot.get("meta") or {}).get("pulse_count"),
    })
