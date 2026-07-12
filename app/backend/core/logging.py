import logging
import json
import sys
from datetime import datetime
import traceback

class StructuredJSONFormatter(logging.Formatter):
    def format(self, record):
        log_data = {
            "timestamp": datetime.now().isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Include exception traceback if present
        if record.exc_info:
            log_data["exception"] = "".join(traceback.format_exception(*record.exc_info))
        
        # Include extra attributes attached to the record
        if hasattr(record, "extra") and isinstance(record.extra, dict):
            log_data.update(record.extra)
            
        return json.dumps(log_data, ensure_ascii=False)

def setup_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    
    # Avoid duplicate handlers if setup is called multiple times
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(StructuredJSONFormatter())
        logger.addHandler(handler)
        logger.propagate = False
        
    return logger

# Specific structured loggers
logger = setup_logger("drymill")
db_logger = setup_logger("drymill.db")
stomp_logger = setup_logger("drymill.stomp")
speed_logger = setup_logger("drymill.speed")
shift_logger = setup_logger("drymill.shift")
api_logger = setup_logger("drymill.api")
