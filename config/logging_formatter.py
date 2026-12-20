"""Minimal structured JSON log formatter (one JSON object per line).

Chosen over a logging library so the format is easy to read, parse in
CloudWatch Logs Insights and redact. Only whitelisted extra fields are
emitted, which keeps secrets and request bodies out of the log stream.
"""

import datetime
import json
import logging

EXTRA_FIELDS = (
    "event",
    "task_id",
    "user_id",
    "method",
    "path",
    "status_code",
    "duration_ms",
    "outcome",
    "client_ip",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)
