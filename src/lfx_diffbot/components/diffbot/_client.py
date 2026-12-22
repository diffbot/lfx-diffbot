"""Shared helpers: token handling, client construction, and error mapping.

Deliberately contains no Component classes: the bundle loader registers any
Component subclass defined in a bundle file.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from diffbot import DiffbotAsync
from diffbot.errors import APIError, AuthError, DiffbotError, ExtractionError, RateLimitError

TOKEN_FIELD_LABEL = "Diffbot API Token"
TOKEN_INFO = (
    "Your Diffbot API token. Store it as a Credential global variable named DIFFBOT_API_TOKEN "
    "(Settings → Global Variables) and select it here."
)


def require_token(value: Any) -> str:
    """Return the token from a str / secret-like value, or raise a friendly error."""
    if value is not None and hasattr(value, "get_secret_value"):
        value = value.get_secret_value()
    token = value.strip() if isinstance(value, str) else ""
    if not token:
        msg = (
            f"A Diffbot API token is required. Set the '{TOKEN_FIELD_LABEL}' field, ideally from a Credential "
            "global variable named DIFFBOT_API_TOKEN (Settings → Global Variables)."
        )
        raise ValueError(msg)
    return token


def _redact(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


def describe_error(exc: Exception, token: str = "") -> str:
    """Map an SDK/httpx error to a user-facing message with the token redacted."""
    if isinstance(exc, AuthError):
        msg = (
            f"Diffbot rejected the API token (HTTP {exc.status_code}). "
            f"Check the '{TOKEN_FIELD_LABEL}' field / DIFFBOT_API_TOKEN global variable."
        )
    elif isinstance(exc, RateLimitError):
        retry_after = getattr(exc, "retry_after", None)
        suffix = f" Retry after {retry_after}s." if retry_after else ""
        msg = f"Diffbot rate limit reached (HTTP 429).{suffix}"
    elif isinstance(exc, ExtractionError):
        msg = f"Diffbot could not extract the page (error {exc.error_code}): {exc.error}"
    elif isinstance(exc, APIError):
        detail = str(exc) or str(exc.body)[:200]
        msg = f"Diffbot API error {exc.status_code}: {detail}"
    elif isinstance(exc, DiffbotError):
        msg = str(exc)
    elif isinstance(exc, httpx.TimeoutException):
        msg = "Diffbot did not respond in time."
    else:
        # Never include the URL: v3 hosts carry token= in the query string.
        msg = f"Could not reach Diffbot ({type(exc).__name__})."
    return _redact(msg, token)


@asynccontextmanager
async def diffbot_client(token: str) -> AsyncIterator[DiffbotAsync]:
    message = None
    try:
        async with DiffbotAsync(token=token) as client:
            yield client
    except (DiffbotError, httpx.HTTPError) as exc:
        message = describe_error(exc, token)
    if message is not None:
        # `from None` suppresses the original exception (which may carry the token in its
        # body) from tracebacks and logs.
        raise ValueError(message) from None


def bounded_int(value: Any, *, label: str, minimum: int, maximum: int, default: int | None = None) -> int:
    if value is None or value == "":
        if default is None:
            msg = f"{label} is required."
            raise ValueError(msg)
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        msg = f"{label} must be a whole number."
        raise ValueError(msg) from None
    if not minimum <= number <= maximum:
        msg = f"{label} must be between {minimum} and {maximum}."
        raise ValueError(msg)
    return number


def clip(text: str, limit: int) -> str:
    if limit and len(text) > limit:
        return text[:limit]
    return text
