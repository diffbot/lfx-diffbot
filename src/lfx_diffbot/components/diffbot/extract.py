import json
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import DropdownInput, IntInput, MessageTextInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_diffbot.components.diffbot._client import (
    TOKEN_FIELD_LABEL,
    TOKEN_INFO,
    bounded_int,
    clip,
    diffbot_client,
    require_token,
)

PAGE_TYPES = ["analyze", "article", "product", "discussion", "job", "image", "video", "list", "event"]


def _validate_url(value: Any) -> str:
    url = (value or "").strip() if isinstance(value, str) else ""
    if not url:
        msg = "A URL is required."
        raise ValueError(msg)
    if any(ch.isspace() for ch in url):
        msg = "The URL must not contain whitespace."
        raise ValueError(msg)
    if len(url) > 2048:
        msg = "The URL is too long (max 2048 characters)."
        raise ValueError(msg)
    if "://" in url and not url.lower().startswith(("http://", "https://")):
        msg = "Only http and https URLs are supported."
        raise ValueError(msg)
    return url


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
            info="1000 to 180000.",
        ),
        IntInput(
            name="max_characters",
            display_name="Max Characters",
            value=0,
            advanced=True,
            info="Truncate the Markdown to this many characters. 0 means no cap.",
        ),
    ]

    outputs = [
        Output(display_name="Markdown", name="content", method="extract_markdown"),
        Output(display_name="Data", name="data", method="extract_page", tool_mode=False),
    ]

    async def _extract(self) -> tuple[str, dict[str, Any]]:
        url = _validate_url(self.url)
        page_type = self.page_type or "analyze"
        if page_type not in PAGE_TYPES:
            msg = f"Page Type must be one of: {', '.join(PAGE_TYPES)}."
            raise ValueError(msg)
        timeout = bounded_int(self.fetch_timeout_ms, label="Fetch Timeout", minimum=1000, maximum=180000, default=30000)
        max_chars = bounded_int(self.max_characters, label="Max Characters", minimum=0, maximum=10_000_000, default=0)
        async with diffbot_client(require_token(self.api_key)) as client:
            response = await client.extract(
                url, api=page_type, fmt="markdown" if page_type == "analyze" else "json", timeout=timeout
            )
        objects = response.get("objects") or []
        if not objects:
            msg = "Diffbot returned no content for this URL."
            raise ValueError(msg)
        obj: dict[str, Any] = dict(objects[0])
        body = next((obj[k] for k in ("content", "markdown", "text", "html") if obj.get(k)), None)
        if not isinstance(body, str):
            body = json.dumps(obj, indent=2)
        title = obj.get("title")
        if title:
            body = f"# {title}\n\nSource: {obj.get('pageUrl') or url}\n\n{body}"
        body = clip(body, max_chars)
        self.status = f"{len(body)} characters"
        meta = {
            "url": url,
            "page_type": page_type,
            "title": title,
            "pageUrl": obj.get("pageUrl"),
            "humanLanguage": obj.get("humanLanguage"),
            "objects": objects,
        }
        return body, meta

    async def extract_markdown(self) -> Message:
        body, _ = await self._extract()
        return Message(text=body)

    async def extract_page(self) -> Data:
        body, meta = await self._extract()
        return Data(data={"text": body, **meta})
