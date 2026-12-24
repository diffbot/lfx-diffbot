import json
import re
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import MultilineInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_diffbot.components.diffbot._client import (
    TOKEN_FIELD_LABEL,
    TOKEN_INFO,
    UnexpectedResponseError,
    diffbot_client,
    require_token,
    reset_shared_results,
    shared_result,
)

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)
# What the SDK's stream parser raises when a chunk is valid JSON of the wrong shape.
_BAD_CHUNK = (AttributeError, TypeError, IndexError, KeyError)
_BAD_CHUNK_MESSAGE = "Diffbot returned an unexpected response."


def _parse_schema(raw: str) -> dict[str, Any] | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    if len(raw) > 20_000:
        msg = "JSON Schema is too long (max 20 KB)."
        raise ValueError(msg)
    try:
        schema = json.loads(raw)
    except json.JSONDecodeError:
        msg = "JSON Schema must be a valid JSON object."
        raise ValueError(msg) from None
    if not isinstance(schema, dict):
        msg = "JSON Schema must be a valid JSON object."
        raise ValueError(msg)
    return schema or None  # "{}" means no schema


class DiffbotLlmAsk(Component):
    display_name = "Diffbot LLM Ask"
    description = (
        "Ask Diffbot's LLM, which answers with citations using live web search and the Knowledge Graph. "
        "Optionally returns JSON matching a schema."
    )
    documentation = "https://docs.diffbot.com"
    icon = "message-square"
    name = "DiffbotLlmAsk"

    inputs = [
        SecretStrInput(name="api_key", display_name=TOKEN_FIELD_LABEL, required=True, info=TOKEN_INFO),
        MultilineInput(
            name="prompt", display_name="Prompt", info="The question to ask.", required=True, tool_mode=True
        ),
        MultilineInput(
            name="system_prompt", display_name="System Prompt", advanced=True, info="Optional instructions."
        ),
        MultilineInput(
            name="json_schema",
            display_name="JSON Schema",
            advanced=True,
            info=(
                "Optional JSON Schema (object). When set, the answer is JSON matching it. Without one (or with {}), "
                "the Structured output is a free-form JSON object."
            ),
        ),
    ]

    outputs = [
        Output(display_name="Answer", name="answer", method="get_answer"),
        Output(display_name="Structured", name="structured", method="get_structured_answer", tool_mode=False),
    ]

    def _messages(self) -> list[dict[str, str]]:
        prompt = (self.prompt or "").strip()
        if not prompt:
            msg = "A prompt is required."
            raise ValueError(msg)
        system = (self.system_prompt or "").strip()
        if len(prompt) > 8000 or len(system) > 8000:
            msg = "Prompt and System Prompt must each be at most 8000 characters."
            raise ValueError(msg)
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        return messages

    def _pre_run_setup(self):
        reset_shared_results(self)

    async def _ask_plain(self, messages: list[dict[str, str]]) -> str:
        token = require_token(self.api_key)

        async def fetch() -> str:
            async with diffbot_client(token) as client:
                try:
                    text = "".join([chunk async for chunk in client.ask(messages)])  # type: ignore[arg-type]
                except _BAD_CHUNK:
                    raise UnexpectedResponseError(_BAD_CHUNK_MESSAGE) from None
                text = _THINK_BLOCK.sub("", text).strip()
                if not text:
                    msg = "Diffbot returned an empty answer. Try again."
                    raise UnexpectedResponseError(msg)
            return text

        return await shared_result(self, ("text", token, json.dumps(messages)), fetch)

    async def _ask_structured(self, messages: list[dict[str, str]], schema: dict[str, Any] | None) -> Any:
        token = require_token(self.api_key)

        async def fetch() -> Any:
            async with diffbot_client(token) as client:
                try:
                    return await client.ask_json(messages, schema)  # type: ignore[arg-type]
                except _BAD_CHUNK:
                    raise UnexpectedResponseError(_BAD_CHUNK_MESSAGE) from None

        return await shared_result(self, ("json", token, json.dumps(messages), json.dumps(schema)), fetch)

    async def get_answer(self) -> Message:
        messages = self._messages()
        schema = _parse_schema(self.json_schema)
        if schema:
            text = json.dumps(await self._ask_structured(messages, schema), indent=2)
        else:
            text = await self._ask_plain(messages)
        self.status = f"{len(text)} characters"
        return Message(text=text)

    async def get_structured_answer(self) -> Data:
        result = await self._ask_structured(self._messages(), _parse_schema(self.json_schema))
        return Data(data=result if isinstance(result, dict) else {"result": result})
