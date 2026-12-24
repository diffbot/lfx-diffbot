import ipaddress
import json
import re
import socket
import unicodedata
from typing import Any
from urllib.parse import urlsplit

from lfx.custom.custom_component.component import Component
from lfx.io import DropdownInput, IntInput, MessageTextInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_diffbot.components.diffbot._client import (
    TOKEN_FIELD_LABEL,
    TOKEN_INFO,
    UnexpectedResponseError,
    bounded_int,
    clip,
    diffbot_client,
    require_token,
    reset_shared_results,
    shared_result,
)

PAGE_TYPES = ["analyze", "article", "product", "discussion", "job", "image", "video", "list", "event"]


DEFAULT_MAX_CHARACTERS = 20_000
MAX_FETCH_TIMEOUT_MS = 120_000
_BODY_KEYS = ("content", "markdown", "text")
_SCHEME_WITH_AUTHORITY = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
# "name:" that is not "host:port" (mailto:, javascript:, file:/...).
_SCHEME_ONLY = re.compile(r"[a-z][a-z0-9+.-]*:(?![0-9]+(?:[/?#]|$))", re.IGNORECASE)


def _ip_address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The address an IP host stands for, or None for a host name. Does no DNS lookups."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:  # shorthand IPv4: 127.1, 2130706433, 0x7f000001, 017700000001
            ip = ipaddress.IPv4Address(socket.inet_aton(host))
        except (OSError, ValueError):
            return None
    # Judge ::ffff:a.b.c.d by its IPv4 address; Python versions disagree about is_global for it.
    return getattr(ip, "ipv4_mapped", None) or ip


def _validate_url(value: Any) -> str:
    """Return ``value`` as an absolute http(s) URL, or raise a friendly error. Does no DNS lookups."""
    url = (value or "").strip() if isinstance(value, str) else ""
    if not url:
        msg = "A URL is required."
        raise ValueError(msg)
    if any(ch.isspace() or unicodedata.category(ch) == "Cc" for ch in url):
        msg = "The URL must not contain whitespace or control characters."
        raise ValueError(msg)
    if not url.lower().startswith(("http://", "https://")):
        if _SCHEME_WITH_AUTHORITY.match(url) or _SCHEME_ONLY.match(url):
            msg = "Only http and https URLs are supported."
            raise ValueError(msg)
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises ValueError when out of range or not a number
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        host = ""
    if not host:
        msg = "The URL is not valid."
        raise ValueError(msg)
    if "@" in parts.netloc:
        msg = "The URL must not contain a user name or password."
        raise ValueError(msg)
    url = parts.scheme + url[len(parts.scheme) :]  # urlsplit lowercases the scheme
    if len(url) > 2048:
        msg = "The URL is too long (max 2048 characters)."
        raise ValueError(msg)
    ip = _ip_address(host)
    is_local_name = host == "localhost" or host.endswith(".localhost")
    if is_local_name or (ip is not None and not ip.is_global):
        msg = "The URL must point to a public host, not localhost or a private address."
        raise ValueError(msg)
    return url


def _without_html(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_html(v) for k, v in value.items() if k != "html"}
    if isinstance(value, list):
        return [_without_html(v) for v in value]
    return value


def _render_object(obj: dict[str, Any], page_type: str, url: str) -> str:
    """Title and source, then (for typed pages) the structured fields as JSON, then the body once."""
    body = next((obj[k] for k in _BODY_KEYS if isinstance(obj.get(k), str) and obj[k].strip()), "")
    title = obj.get("title")
    parts = [f"# {title}" if isinstance(title, str) and title else "", f"Source: {obj.get('pageUrl') or url}"]
    if page_type != "analyze" or not body:
        fields = _without_html({k: v for k, v in obj.items() if k not in _BODY_KEYS})
        parts.append(json.dumps(fields, indent=2, ensure_ascii=False))
    parts.append(body)
    return "\n\n".join(x for x in parts if x)


def _render(objects: list[dict[str, Any]], page_type: str, url: str, max_chars: int) -> str:
    """Render objects in order until the cap is reached, saying how many were left out."""
    text = _render_object(objects[0], page_type, url)
    omitted = 0
    for index in range(1, len(objects)):
        longer = f"{text}\n\n---\n\n{_render_object(objects[index], page_type, url)}"
        if max_chars and len(longer) > max_chars:
            omitted = len(objects) - index
            break
        text = longer
    note = f"\n\n[{omitted} more object(s) left out]" if omitted else ""
    if max_chars and len(note) >= max_chars:
        return clip(text + note, max_chars)
    return clip(text, max_chars - len(note) if max_chars else 0) + note


class DiffbotExtract(Component):
    display_name = "Diffbot Extract"
    description = (
        "Fetch a web page by URL and return its main content as clean Markdown (or structured fields for articles, "
        "products, discussions, jobs, …), with boilerplate removed."
    )
    documentation = "https://docs.diffbot.com"
    icon = "file-text"
    name = "DiffbotExtract"

    inputs = [
        SecretStrInput(name="api_key", display_name=TOKEN_FIELD_LABEL, required=True, info=TOKEN_INFO),
        MessageTextInput(
            name="url",
            display_name="URL",
            info="The page to extract (http or https).",
            required=True,
            tool_mode=True,
        ),
        DropdownInput(
            name="page_type",
            display_name="Page Type",
            options=PAGE_TYPES,
            value="analyze",
            info="'analyze' auto-detects the page type and returns Markdown.",
            tool_mode=True,
        ),
        IntInput(
            name="fetch_timeout_ms",
            display_name="Fetch Timeout (ms)",
            value=30000,
            advanced=True,
            info="1000 to 120000.",
        ),
        IntInput(
            name="max_characters",
            display_name="Max Characters",
            value=DEFAULT_MAX_CHARACTERS,
            advanced=True,
            info=(
                "Truncate the Markdown to this many characters. 0 means no cap. The Data output's 'objects' field "
                "is never truncated."
            ),
        ),
    ]

    outputs = [
        Output(display_name="Markdown", name="content", method="extract_markdown"),
        Output(display_name="Data", name="data", method="extract_page", tool_mode=False),
    ]

    def _pre_run_setup(self):
        reset_shared_results(self)

    async def _extract(self) -> tuple[str, dict[str, Any]]:
        url = _validate_url(self.url)
        page_type = self.page_type or "analyze"
        if page_type not in PAGE_TYPES:
            msg = f"Page Type must be one of: {', '.join(PAGE_TYPES)}."
            raise ValueError(msg)
        timeout = bounded_int(
            self.fetch_timeout_ms, label="Fetch Timeout", minimum=1000, maximum=MAX_FETCH_TIMEOUT_MS, default=30000
        )
        max_chars = bounded_int(
            self.max_characters,
            label="Max Characters",
            minimum=0,
            maximum=10_000_000,
            default=DEFAULT_MAX_CHARACTERS,
        )
        token = require_token(self.api_key)

        async def fetch() -> tuple[str, dict[str, Any]]:
            async with diffbot_client(token) as client:
                try:
                    response = await client.extract(
                        url, api=page_type, fmt="markdown" if page_type == "analyze" else "json", timeout=timeout
                    )
                except TypeError:  # the SDK got a JSON body that is not an object
                    response = None
                if not isinstance(response, dict):
                    msg = "Diffbot returned an unexpected response."
                    raise UnexpectedResponseError(msg)
            objects = response.get("objects")
            usable: list[Any] = [o for o in objects if isinstance(o, dict)] if isinstance(objects, list) else []
            if not usable:
                msg = "Diffbot returned no content for this URL."
                raise ValueError(msg)
            first = usable[0]
            meta = {
                "url": url,
                "page_type": page_type,
                "title": first.get("title"),
                "pageUrl": first.get("pageUrl"),
                "humanLanguage": first.get("humanLanguage"),
                "objects": objects,
            }
            return _render(usable, page_type, url, max_chars), meta

        body, meta = await shared_result(self, (token, url, page_type, timeout, max_chars), fetch)
        self.status = f"{len(body)} characters"
        return body, meta

    async def extract_markdown(self) -> Message:
        body, _ = await self._extract()
        return Message(text=body)

    async def extract_page(self) -> Data:
        body, meta = await self._extract()
        return Data(data={"text": body, **meta})
