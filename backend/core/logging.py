"""Logging configuration.

A single ``configure_logging`` call sets up the root logger at startup. Every
module then uses ``logging.getLogger(__name__)`` as usual — no custom logger
wrapper, no global state beyond the stdlib.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

_CONFIGURED = False

# LogRecord attributes that are always present; anything else on the record was
# added by the caller via `extra=` and is worth emitting in JSON mode.
_STANDARD_RECORD_KEYS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__)


class JsonFormatter(logging.Formatter):
    """Render log records as single-line JSON for machine ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        """Serialise ``record`` to a JSON string."""
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_KEYS and key != "taskName":
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    """Configure the root logger.

    Args:
        level: Logging level name, e.g. ``"INFO"``.
        fmt: ``"text"`` for human-readable output, ``"json"`` for structured logs.

    Repeated calls are ignored so that importing the app twice (as uvicorn's
    reloader does) does not attach duplicate handlers.
    """
    global _CONFIGURED  # noqa: PLW0603 - module-level guard is the simplest option
    if _CONFIGURED:
        return

    handler = logging.StreamHandler(sys.stdout)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # uvicorn installs its own handlers; let records propagate to ours instead
    # so that every line shares one format.
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    _CONFIGURED = True
