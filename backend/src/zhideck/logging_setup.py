"""Structured JSON logging with a fixed context and secret / message-body redaction (T-123).

Every record carries ``tenant_id``, ``run_id``, ``trace_id`` and ``request_id`` (null when not applicable). The context
is a mutable dict held in a ContextVar: the request middleware creates it, and dependencies running in the thread pool
can fill in the tenant even though they run in a copied context.

Redaction is a second line of defence. The first is that code never logs message bodies or credentials; this filter
removes anything that slips through — known secret shapes inside text, and fields whose *name* says they hold content.
"""
import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from zhideck.config import settings

CONTEXT_FIELDS = ("tenant_id", "run_id", "trace_id", "request_id")
_context: ContextVar[dict[str, str | None] | None] = ContextVar("beework_log_context", default=None)

# Record attributes that are standard, or ours; anything else passed with ``extra=`` is a custom field.
_STANDARD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime", "taskName", *CONTEXT_FIELDS}
# A custom field with one of these names is dropped, whatever it holds: it is message content or a credential.
_SENSITIVE_FIELD = re.compile(r"(message|content|body|prompt|text|answer|query|password|passwd|secret|token|api_?key|authorization|cookie|credential)", re.I)
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [redacted]"),
    (re.compile(r"\bbw1\.[0-9a-f]{32}\.[A-Za-z0-9_=-]+"), "[redacted]"),
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{8,}"), "[redacted]"),
    (re.compile(r"\bgAAAA[A-Za-z0-9_=-]{20,}"), "[redacted]"),  # a bare Fernet token
    (re.compile(r"(?i)\b(token|password|passwd|secret|api[_-]?key|access[_-]?key|authorization|signature)(\"?\s*[:=]\s*\"?)[^\s&\",;}]+"), r"\1\2[redacted]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[redacted]"),  # a JWT
)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def start_context(request_id: str) -> dict[str, str | None]:
    context: dict[str, str | None] = {name: None for name in CONTEXT_FIELDS}
    context["request_id"] = request_id
    _context.set(context)
    return context


def bind(**fields: object) -> None:
    """Set context fields (e.g. ``bind(tenant_id=..., run_id=...)``). Creates a context outside a request, e.g. in the Worker."""
    context = _context.get()
    if context is None:
        context = {name: None for name in CONTEXT_FIELDS}
        _context.set(context)
    for name, value in fields.items():
        if name in CONTEXT_FIELDS:
            context[name] = None if value is None else str(value)


def clear_context() -> None:
    _context.set(None)


def current_context() -> dict[str, str | None]:
    return dict(_context.get() or {name: None for name in CONTEXT_FIELDS})


class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        context = _context.get() or {}
        for name in CONTEXT_FIELDS:
            if getattr(record, name, None) is None:
                setattr(record, name, context.get(name))
        return True


class RedactFilter(logging.Filter):
    """Redacts secret shapes in the message and drops custom fields that look like content or credentials."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # a bad format string must not lose the record
            message = str(record.msg)
        record.msg, record.args = redact(message), None
        for name in [n for n in record.__dict__ if n not in _STANDARD and _SENSITIVE_FIELD.search(n)]:
            record.__dict__[name] = "[redacted]"
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in CONTEXT_FIELDS:
            payload[name] = getattr(record, name, None)
        for name, value in record.__dict__.items():
            if name not in _STANDARD:
                payload[name] = value
        if record.exc_text:
            payload["exception"] = record.exc_text
        elif record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str | None = None, stream: Any = None) -> None:
    """Install one JSON (or plain-text) handler on the root logger. Safe to call more than once."""
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.addFilter(ContextFilter())
    handler.addFilter(RedactFilter())
    if settings.log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s [req=%(request_id)s tenant=%(tenant_id)s] %(message)s")
        )
    handler._beework = True  # type: ignore[attr-defined]
    root = logging.getLogger()
    for existing in [h for h in root.handlers if getattr(h, "_beework", False)]:
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel((level or settings.log_level).upper())
    # uvicorn installs its own handlers; route them through ours so access lines are redacted and structured too.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        target.handlers = []
        target.propagate = True
    # Our own "request" line (route template, status, duration, request id) replaces uvicorn's, which carries raw paths.
    logging.getLogger("uvicorn.access").disabled = True
