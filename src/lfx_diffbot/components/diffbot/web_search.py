from lfx.custom.custom_component.component import Component
from lfx.io import DropdownInput, IntInput, MessageTextInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.dataframe import DataFrame

from lfx_diffbot.components.diffbot._client import (
    TOKEN_FIELD_LABEL,
    TOKEN_INFO,
    bounded_int,
    diffbot_client,
    require_list,
    require_token,
    reset_shared_results,
    shared_result,
)
from lfx_diffbot.components.diffbot._shape import as_text

SNIPPET_LENGTHS = ["short", "medium", "long", "full"]


class DiffbotWebSearch(Component):
    display_name = "Diffbot Web Search"
    description = (
        "Search the live web with Diffbot and get ranked pages with relevant text snippets, titles, URLs and dates. "
        "Use for current events or facts not in the Knowledge Graph."
    )
    documentation = "https://docs.diffbot.com"
    icon = "search"
    name = "DiffbotWebSearch"

    inputs = [
        SecretStrInput(name="api_key", display_name=TOKEN_FIELD_LABEL, required=True, info=TOKEN_INFO),
        MessageTextInput(
            name="query",
            display_name="Query",
            info="The search query.",
            required=True,
            tool_mode=True,
        ),
        IntInput(name="max_results", display_name="Max Results", value=5, advanced=True, info="1 to 50."),
        DropdownInput(
            name="snippet_length",
            display_name="Snippet Length",
            options=SNIPPET_LENGTHS,
            value="long",
            advanced=True,
        ),
        IntInput(
            name="max_tokens",
            display_name="Max Tokens",
            value=0,
            advanced=True,
            info="Token budget for snippets. 0 uses the API default.",
        ),
    ]

    outputs = [
        Output(display_name="Results", name="results", method="search_web"),
        Output(display_name="Table", name="dataframe", method="search_web_dataframe", tool_mode=False),
    ]

    def _pre_run_setup(self):
        reset_shared_results(self)

    async def search_web(self) -> list[Data]:
        query = (self.query or "").strip()
        if not query:
            msg = "A search query is required."
            raise ValueError(msg)
        size = bounded_int(self.max_results, label="Max Results", minimum=1, maximum=50, default=5)
        max_tokens = bounded_int(self.max_tokens, label="Max Tokens", minimum=0, maximum=100000, default=0)
        if self.snippet_length not in SNIPPET_LENGTHS:
            msg = f"Snippet Length must be one of: {', '.join(SNIPPET_LENGTHS)}."
            raise ValueError(msg)
        snippet_length = self.snippet_length
        token = require_token(self.api_key)

        async def fetch() -> list[Data]:
            async with diffbot_client(token) as client:
                response = await client.web_search(
                    query,
                    num_results=size,
                    snippet_length=snippet_length,
                    max_tokens=max_tokens or None,
                )
                results = require_list(response, "search_results")
            rows = []
            for item in results:
                if not isinstance(item, dict):
                    continue
                payload = {
                    "text": as_text(item.get("content")),
                    "title": item.get("title"),
                    "url": item.get("pageUrl"),
                    "score": item.get("score"),
                    "date": item.get("date"),
                }
                rows.append(Data(data={k: v for k, v in payload.items() if v is not None}))
            return rows

        rows = await shared_result(self, (token, query, size, snippet_length, max_tokens), fetch)
        self.status = f"{len(rows)} results"
        return rows

    async def search_web_dataframe(self) -> DataFrame:
        return DataFrame(await self.search_web())
