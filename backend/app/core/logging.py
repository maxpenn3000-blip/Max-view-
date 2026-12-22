"""Logging setup. Every record is redacted before any handler sees it, so provider keys
(e.g. FRED's ``api_key`` query parameter, which httpx logs with each request URL), auth
headers and database passwords never reach stdout, files or `docker compose logs`."""

import logging
import re
import sys

_MASK = "***"
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # query parameters / form fields: api_key=..., token=..., password=...
    (re.compile(r"(?i)\b((?:api[_-]?key|apikey|access[_-]?token|token|secret|password|"
                r"passwd|client[_-]?secret|signature)=)[^&\s\"']+"), rf"\1{_MASK}"),
    # Authorization headers
    (re.compile(r"(?i)\b(authorization:\s*(?:bearer|basic|token)\s+)\S+"), rf"\1{_MASK}"),
    # vendor key headers, e.g. APCA-API-KEY-ID / APCA-API-SECRET-KEY / X-Api-Key
    (re.compile(r"(?i)\b((?:apca-api-(?:key-id|secret-key)|x-api-key|api-key)\s*[:=]\s*)\S+"),
     rf"\1{_MASK}"),
    # credentials inside URLs: scheme://user:password@host
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@\s/]+@"), rf"\1{_MASK}@"),
]


def redact(text: str) -> str:
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


class RedactingFormatter(logging.Formatter):
    """Second line of defence: also covers formatted tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


_installed = False


def _install_record_factory() -> None:
    global _installed
    if _installed:
        return
    base = logging.getLogRecordFactory()

    def factory(*args, **kwargs) -> logging.LogRecord:  # type: ignore[no-untyped-def]
        record = base(*args, **kwargs)
        try:
            msg = record.getMessage()
        except Exception:  # a broken format string: leave it for logging to report
            return record
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, ()
        return record

    logging.setLogRecordFactory(factory)
    _installed = True


def configure_logging(level: str = "INFO") -> None:
    _install_record_factory()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    if not any(isinstance(h.formatter, RedactingFormatter) for h in root.handlers):
        root.addHandler(handler)
    root.setLevel(level)
