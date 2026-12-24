"""Shared helpers: token handling, client construction, and error mapping.

Deliberately contains no Component classes: the bundle loader registers any
Component subclass defined in a bundle file.
"""

import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Hashable
from contextlib import asynccontextmanager
from typing import Any

import httpx
from diffbot import DiffbotAsync, RetryPolicy
from diffbot.errors import APIError, AuthError, DiffbotError, ExtractionError, RateLimitError

TOKEN_FIELD_LABEL = "Diffbot API Token"
TOKEN_INFO = (
    "Your Diffbot API token. Store it as a Credential global variable named DIFFBOT_API_TOKEN "
    "(Settings → Global Variables) and select it here."
)


REQUEST_TIMEOUT_S = 60.0
# Two attempts, not the SDK's three: a timed-out call may already have been billed.
RETRY_POLICY = RetryPolicy(max_attempts=2)
MAX_ERROR_CHARS = 1000
TRUNCATION_MARKER = "[truncated]"
_SHARED_RESULTS = "_diffbot_shared_results"


class UnexpectedResponseError(DiffbotError):
    """A successful HTTP response that does not have the expected content."""


_TOKEN_QUERY_RE = re.compile(r"([?&]token=)[^&\s\"']+")


class _TokenRedactingFilter(logging.Filter):
    """Redact ``token=<value>`` query parameters from log records (httpx logs full request URLs at INFO)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # never break logging
            return True
        redacted = _TOKEN_QUERY_RE.sub(r"\1***", message)
        if redacted != message:
            record.msg = redacted
            record.args = None
        return True


def install_token_redacting_filter() -> None:
    """Idempotently attach the redacting filter to the ``httpx`` logger."""
    logger = logging.getLogger("httpx")
    if not any(isinstance(f, _TokenRedactingFilter) for f in logger.filters):
        logger.addFilter(_TokenRedactingFilter())


install_token_redacting_filter()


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
    if not token.isascii() or not token.isprintable() or any(ch.isspace() for ch in token):
        # Never echo the value: it is (most of) a real token.
        msg = (
            f"The '{TOKEN_FIELD_LABEL}' value contains spaces, curly quotes, or other characters a token "
            "cannot have. Copy the token again."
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
        # Redact before slicing so a token cut in half cannot slip through.
        detail = exc.message or _redact(str(exc.body), token)[:200]
        msg = f"Diffbot API error {exc.status_code}: {detail}"
    elif isinstance(exc, DiffbotError):
        msg = str(exc)
    elif isinstance(exc, httpx.TimeoutException):
        msg = "Diffbot did not respond in time."
    elif isinstance(exc, httpx.InvalidURL):
        msg = "The request could not be built: the query or URL is too long or malformed."
    elif isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError)):
        msg = "Diffbot returned a response that was not valid JSON."
    else:
        # Never include the URL: v3 hosts carry token= in the query string.
        msg = f"Could not reach Diffbot ({type(exc).__name__})."
    return clip(_redact(msg, token), MAX_ERROR_CHARS)


@asynccontextmanager
async def diffbot_client(token: str) -> AsyncIterator[DiffbotAsync]:
    install_token_redacting_filter()
    message = None
    try:
        async with DiffbotAsync(token=token, timeout=REQUEST_TIMEOUT_S, retry=RETRY_POLICY) as client:
            yield client
    except (DiffbotError, httpx.HTTPError, httpx.InvalidURL, json.JSONDecodeError, UnicodeDecodeError) as exc:
        message = describe_error(exc, token)
    if message is not None:
        # `from None` suppresses the original exception (which may carry the token in its
        # body) from tracebacks and logs.
        raise ValueError(message) from None


def require_list(response: Any, key: str) -> list[Any]:
    """Return ``response[key]``; a missing list is an error, an empty one is a valid result."""
    if isinstance(response, dict):
        if isinstance(response.get(key), list):
            return response[key]
        detail = response.get("error") or response.get("message")
    else:
        detail = None
    msg = f"Diffbot returned an unexpected response (no '{key}' list)."
    if isinstance(detail, str):
        msg = f"{msg} {detail}"
    raise UnexpectedResponseError(msg)


async def shared_result(component: Any, key: Hashable, fetch: Callable[[], Awaitable[Any]]) -> Any:
    """Run ``fetch`` once per run and ``key``, so a component's two outputs send (and bill) one request.

    ``key`` must describe the whole request. Components clear the store in ``_pre_run_setup``.
    """
    results = component.__dict__.setdefault(_SHARED_RESULTS, {})
    if key not in results:
        results[key] = await fetch()
    return results[key]


def reset_shared_results(component: Any) -> None:
    component.__dict__.pop(_SHARED_RESULTS, None)


def whole_number(value: Any, label: str) -> int:
    """``int(value)``, rejecting booleans, fractions, and infinity instead of coercing them."""
    msg = f"{label} must be a whole number."
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError(msg)
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(msg) from None


def bounded_int(value: Any, *, label: str, minimum: int, maximum: int, default: int | None = None) -> int:
    if value is None or value == "":
        if default is None:
            msg = f"{label} is required."
            raise ValueError(msg)
        return default
    number = whole_number(value, label)
    if not minimum <= number <= maximum:
        msg = f"{label} must be between {minimum} and {maximum}."
        raise ValueError(msg)
    return number


def clip(text: str, limit: int) -> str:
    """Cut ``text`` to ``limit`` characters (0 means no cap), ending with a marker that fits within the limit."""
    if not limit or len(text) <= limit:
        return text
    if limit <= len(TRUNCATION_MARKER):
        return text[:limit]
    return text[: limit - len(TRUNCATION_MARKER)] + TRUNCATION_MARKER
