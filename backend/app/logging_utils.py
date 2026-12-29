"""Structured JSON logging helper aligned with Cloud Run's free 50 GiB/mo logging tier."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> datetime:
    return datetime.now(IST)


def format_ist(dt: datetime | None = None) -> str:
    target = dt or now_ist()
    if target.tzinfo is None:
        target = target.replace(tzinfo=IST)
    else:
        target = target.astimezone(IST)
    return target.strftime("%Y-%m-%d %H:%M:%S")


def indian_fy(dt: datetime) -> str:
    """Return Indian Financial Year label (Apr-Mar), e.g., 2026-12 -> 'FY2026-27'."""
    if dt.month >= 4:
        return f"FY{dt.year}-{str(dt.year + 1)[-2:]}"
    return f"FY{dt.year - 1}-{str(dt.year)[-2:]}"


def month_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m")


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "severity": record.levelname,
            "timestamp": format_ist(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_fields = getattr(record, "structured", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        return json.dumps(payload, default=str)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def log_event(logger: logging.Logger, message: str, **fields: Any) -> None:
    logger.info(message, extra={"structured": fields})
