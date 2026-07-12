import re
from fastapi import Header, HTTPException, status, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from core.config import API_KEY, ALLOWED_CORS_ORIGINS
from core.logging import api_logger

async def verify_api_key(x_api_key: str = Header(None)):
    # Bypass verification if API_KEY is not defined
    if not API_KEY:
        return
    
    if x_api_key != API_KEY:
        api_logger.warning("API Key authentication failed", extra={"extra": {"provided_key_provided": bool(x_api_key)}})
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing X-API-Key header"
        )

def setup_cors(app: FastAPI):
    # Regex to match localhost, 127.0.0.1 (any port), 192.168.x.x, 10.x.x.x, 172.16.x.x-172.31.x.x
    local_origin_regex = (
        r"^https?://(localhost|127\.0\.0\.1"
        r"|192\.168\.\d{1,3}\.\d{1,3}"
        r"|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
        r"|172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})"
        r"(:\d+)?$"
    )
    
    # Origins listed in .env
    allowed_origins = list(ALLOWED_CORS_ORIGINS)
    if not allowed_origins:
        allowed_origins = ["http://localhost", "http://localhost:8000"]
        
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_origin_regex=local_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    api_logger.info("CORS configured successfully with local network regex rules")
