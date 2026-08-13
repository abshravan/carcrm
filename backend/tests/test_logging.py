"""Tests for log formatting."""

from __future__ import annotations

import json
import logging

from backend.core.logging import JsonFormatter


def _record(**kwargs: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="carcrm.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="job %s accepted",
        args=("J-1",),
        exc_info=None,
    )
    for key, value in kwargs.items():
        setattr(record, key, value)
    return record


def test_json_formatter_emits_the_core_fields() -> None:
    payload = json.loads(JsonFormatter().format(_record()))

    assert payload["level"] == "INFO"
    assert payload["logger"] == "carcrm.test"
    assert payload["message"] == "job J-1 accepted"
    assert payload["timestamp"]


def test_json_formatter_includes_extra_context() -> None:
    """Fields passed via ``extra=`` must survive into the structured output."""
    payload = json.loads(JsonFormatter().format(_record(job_id="J-1", role="reception")))

    assert payload["job_id"] == "J-1"
    assert payload["role"] == "reception"


def test_json_formatter_serialises_exceptions() -> None:
    try:
        msg = "boom"
        raise ValueError(msg)
    except ValueError:
        import sys

        record = _record()
        record.exc_info = sys.exc_info()

    payload = json.loads(JsonFormatter().format(record))

    assert "ValueError: boom" in payload["exception"]


def test_json_output_is_a_single_line() -> None:
    """Multi-line records would break line-oriented log shippers."""
    formatted = JsonFormatter().format(_record(note="first\nsecond"))

    assert "\n" not in formatted
    assert json.loads(formatted)["note"] == "first\nsecond"
