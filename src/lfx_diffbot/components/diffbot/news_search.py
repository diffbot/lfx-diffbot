from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, DropdownInput, IntInput, MessageTextInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.dataframe import DataFrame

from lfx_diffbot.components.diffbot._client import (
    TOKEN_FIELD_LABEL,
    TOKEN_INFO,
    bounded_int,
    diffbot_client,
    require_token,
)
from lfx_diffbot.components.diffbot._dql import LANGUAGES, build_news_query
from lfx_diffbot.components.diffbot._shape import entities_to_data


class DiffbotNewsSearch(Component):
    display_name = "Diffbot News Search"
    description = "Find news articles in the Diffbot Knowledge Graph that mention an entity or match title/text/publisher/language/date filters, newest first."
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
        IntInput(name="offset", display_name="Offset", value=0, advanced=True, info="Number of results to skip."),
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
        offset = bounded_int(self.offset, label="Offset", minimum=0, maximum=10000, default=0)
        async with diffbot_client(require_token(self.api_key)) as client:
            response = await client.dql(query, size=size, from_=offset)
        rows = entities_to_data(
            response, "article", full_records=bool(self.full_records), include_text=bool(self.include_text)
        )
        self.status = f"{len(rows)} results\n{query}"
        return rows

    async def search_news_dataframe(self) -> DataFrame:
        return DataFrame(await self.search_news())
