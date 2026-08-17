import logging
import json
from datetime import datetime, timezone

class StructuredLogger:
    def __init__(self, name: str = "pseudogram"):
        self.logger = logging.getLogger(name)
        if not self.logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter('%(message)s'))
            self.logger.addHandler(handler)
            self.logger.setLevel(logging.INFO)

    def log(self, level: str, message: str, **kwargs):
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level.upper(),
            "message": message,
            **{k: v for k, v in kwargs.items() if v is not None}
        }
        formatted = json.dumps(log_entry)
        if level.lower() == "error":
            self.logger.error(formatted)
        elif level.lower() == "warning":
            self.logger.warning(formatted)
        elif level.lower() == "debug":
            self.logger.debug(formatted)
        else:
            self.logger.info(formatted)

logger = StructuredLogger()
