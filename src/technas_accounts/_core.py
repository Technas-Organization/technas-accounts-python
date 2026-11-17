"""The shared Technas core: secret, errors, one HTTP call. Kept tiny on purpose.

The same file ships in every thin Technas package (``technas-accounts`` today): a product
package never pulls another product in. Error messages never quote the secret.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

DEFAULT_BASE_URL = "https://pay-api.technas.fr"
#: Read in this order when no secret is passed.
SECRET_ENVS = ("TECHNAS_SECRET", "TECHNAS_PAY_SECRET")
_SECRET_RE = re.compile(r"^tps_(live|test)_([^.\s]+)\.([^.\s]+)$")
_SEGMENT_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_RETRYABLE = {"rate_limited", "unavailable"}


class TechnasError(Exception):
    """An error returned by Technas, or caught before any call (``status`` is then 0).

    ``code`` is stable: test it, not the message (``user_not_found``, ``accounts_not_enabled``,
    ``unknown_role``, ``rate_limited``…). ``retryable`` tells whether sending THE SAME call again
    makes sense.
    """

    def __init__(self, code: str, message: str, status: int = 0, errors: Optional[List[Dict[str, str]]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.errors = errors or []

    @property
    def retryable(self) -> bool:
        return self.code in _RETRYABLE or self.status >= 500

    def __repr__(self) -> str:
        return f"TechnasError(code={self.code!r}, status={self.status})"


@dataclass(frozen=True)
class Secret:
    mode: str
    api_key: str
    webhook_secret: str


def parse_secret(secret: Optional[str]) -> Secret:
    raw = secret
    if raw is None:
        raw = next((os.environ[name] for name in SECRET_ENVS if os.environ.get(name)), None)
    match = _SECRET_RE.match(raw or "")
    if not match:
        # Never quote the value received: it would end up in logs.
        raise TechnasError("invalid_secret", f"Technas secret missing or malformed. Check the {SECRET_ENVS[0]} variable.")
    return Secret(mode=match.group(1), api_key=match.group(2), webhook_secret=match.group(3))


def segment(identifier: Any) -> str:
    """An identifier placed in a URL path, refused before any call unless ``[A-Za-z0-9_-]{1,128}``."""
    if not isinstance(identifier, str) or not _SEGMENT_RE.fullmatch(identifier):
        raise TechnasError("invalid_request", "Invalid identifier")
    return identifier


def headers(secret: Secret, user_agent: str, with_body: bool) -> Dict[str, str]:
    out = {"Authorization": f"Bearer {secret.api_key}", "User-Agent": user_agent}
    if with_body:
        out["Content-Type"] = "application/json"
    return out


def result(status: int, text: str, parse_json: Any) -> Any:
    """The decoded body of a response, or the ``TechnasError`` it carries."""
    try:
        data = parse_json() if text else None
    except ValueError:
        data = None
    if status >= 400:
        if isinstance(data, dict) and "code" in data:
            raise TechnasError(str(data["code"]), str(data.get("message", "")), status, data.get("errors"))
        raise TechnasError("unavailable" if status >= 500 else "request_refused", f"HTTP {status}", status)
    return data
