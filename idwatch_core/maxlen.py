"""Configurable length limits persisted in ``BASE.maxlen``.

Two values live here:

- ``max_body``: max JSON request body bytes scanned by the matcher.
- ``min_get_resp_len``: minimum GET response length kept by ingest.

Defaults stay 65536 / 700 so existing sessions behave exactly as before.
The TUI edits this file through :class:`MaxLenConfig`; ingest reads the same
in-memory object, so a change applies to the next event without a restart.
"""
import os
import threading

from .utils import MAX_BODY_DEFAULT

MIN_GET_RESP_LEN_DEFAULT = 700


def _as_positive_int(text, minimum):
    try:
        value = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return value if value >= minimum else None


class MaxLenConfig:
    """Mutable, thread-safe length limits backed by a small text file."""

    def __init__(self, path, max_body=MAX_BODY_DEFAULT,
                 min_get_resp_len=MIN_GET_RESP_LEN_DEFAULT):
        self.path = path
        self._lock = threading.RLock()
        self.max_body = int(max_body)
        self.min_get_resp_len = int(min_get_resp_len)

    @classmethod
    def load(cls, path):
        """Read ``path``; missing or malformed keys fall back to defaults."""
        config = cls(path)
        if not path or not os.path.exists(path):
            return config
        try:
            with open(path, "r", encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except (OSError, UnicodeDecodeError):
            return config
        for line in lines:
            text = line.strip()
            if not text or text.startswith("#") or "=" not in text:
                continue
            key, raw_value = text.split("=", 1)
            key = key.strip()
            if key == "max_body":
                value = _as_positive_int(raw_value, 1)
                if value is not None:
                    config.max_body = value
            elif key == "min_get_resp_len":
                value = _as_positive_int(raw_value, 0)
                if value is not None:
                    config.min_get_resp_len = value
        return config

    def as_dict(self):
        with self._lock:
            return {
                "max_body": self.max_body,
                "min_get_resp_len": self.min_get_resp_len,
            }

    def set(self, max_body=None, min_get_resp_len=None):
        """Validate and update values in memory, then persist atomically."""
        with self._lock:
            if max_body is not None:
                value = _as_positive_int(max_body, 1)
                if value is None:
                    raise ValueError("max_body harus bilangan bulat > 0")
                self.max_body = value
            if min_get_resp_len is not None:
                value = _as_positive_int(min_get_resp_len, 0)
                if value is None:
                    raise ValueError("min_get_resp_len harus bilangan bulat >= 0")
                self.min_get_resp_len = value
            self.save()
            return self.as_dict()

    def save(self):
        """Write the config atomically (comments are informational only)."""
        if not self.path:
            raise ValueError("path BASE.maxlen tidak tersedia")
        with self._lock:
            parent = os.path.dirname(self.path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            payload = (
                "# idwatch length limits (edit via TUI key l)\n"
                f"max_body={self.max_body}\n"
                f"min_get_resp_len={self.min_get_resp_len}\n"
            )
            tmp = f"{self.path}.tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp, self.path)
