from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, DropdownInput, IntInput, MessageTextInput, Output, SecretStrInput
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
from lfx_diffbot.components.diffbot._dql import LANGUAGES, build_news_query, needs_archive
from lfx_diffbot.components.diffbot._shape import count_label, entities_to_data


class DiffbotNewsSearch(Component):
    display_name = "Diffbot News Search"
    description = (
        "Find news articles in the Diffbot Knowledge Graph that mention an entity or match "
        "title/text/publisher/language/date filters, newest first. By default only about the last 6 months are "
        "searched; set Since or Until to an older date to reach earlier articles."
    )
    documentation = "https://docs.diffbot.com"
    icon = "newspaper"
    name = "DiffbotNewsSearch"

    inputs = [
        SecretStrInput(name="api_key", display_name=TOKEN_FIELD_LABEL, required=True, info=TOKEN_INFO),
        MessageTextInput(
            name="mentions",
            display_name="Mentions",
            info="Comma-separated entities or topics mentioned (max 5).",
            tool_mode=True,
        ),
        MessageTextInput(
            name="article_text", display_name="Article Text", info="Text the article contains.", tool_mode=True
        ),
        MessageTextInput(
            name="article_title", display_name="Article Title", info="Text the title contains.", tool_mode=True
        ),
        MessageTextInput(name="publisher", display_name="Publisher", info="Publisher site name.", tool_mode=True),
        DropdownInput(
            name="language",
            display_name="Language",
            options=LANGUAGES,
            value="Any",
            info="Article language code.",
            tool_mode=True,
        ),
        MessageTextInput(name="since", display_name="Since", info="Earliest date, YYYY-MM-DD.", tool_mode=True),
        MessageTextInput(name="until", display_name="Until", info="Latest date, YYYY-MM-DD.", tool_mode=True),
        BoolInput(
            name="include_text",
            display_name="Include Article Text",
            value=False,
            advanced=True,
            info="Include the article body (clipped to 4000 characters).",
        ),
        IntInput(name="max_results", display_name="Max Results", value=10, advanced=True, info="1 to 100."),
        BoolInput(
            name="full_records",
            display_name="Full Records",
            value=False,
            advanced=True,
            info="Return complete Knowledge Graph records instead of a compact summary.",
        ),
    ]

    outputs = [
        Output(display_name="Results", name="results", method="search_news"),
        Output(display_name="Table", name="dataframe", method="search_news_dataframe", tool_mode=False),
    ]

    def _pre_run_setup(self):
        reset_shared_results(self)

    async def search_news(self) -> list[Data]:
        query = build_news_query(
            mentions=self.mentions,
            article_text=self.article_text,
            article_title=self.article_title,
            publisher=self.publisher,
            language=self.language,
            since=self.since,
            until=self.until,
        )
        size = bounded_int(self.max_results, label="Max Results", minimum=1, maximum=100, default=10)
        include_text = bool(self.include_text)
        full_records = bool(self.full_records)
        archive = needs_archive(self.since, self.until)
        token = require_token(self.api_key)

        async def fetch() -> tuple[list[Data], int, list[str]]:
            response: Any
            async with diffbot_client(token) as client:
                if archive:
                    # searchArchive is a query-string parameter; client.dql(extra=...) would put it in the body.
                    raw = await client.request(
                        "POST",
                        client.dql_url,
                        params={"token": client.token, "searchArchive": 1},
                        json={"query": query, "size": size},
                    )
                    response = raw.json()
                else:
                    response = await client.dql(query, size=size)
                items = require_list(response, "data")
            rows, total = entities_to_data(items, "article", full_records=full_records, include_text=include_text)
            rewrites = response.get("rewrites")
            reasons = [
                r["reason"]
                for r in (rewrites if isinstance(rewrites, list) else [])
                if isinstance(r, dict) and isinstance(r.get("reason"), str)
            ]
            return rows, total, reasons

        key = (token, query, size, archive, include_text, full_records)
        rows, total, reasons = await shared_result(self, key, fetch)
        self.status = "\n".join([count_label(len(rows), total), query, *reasons])
        return rows

    async def search_news_dataframe(self) -> DataFrame:
        return DataFrame(await self.search_news())
