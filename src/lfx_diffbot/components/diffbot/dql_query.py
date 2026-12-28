import json

from lfx.custom.custom_component.component import Component
from lfx.io import IntInput, MultilineInput, Output, SecretStrInput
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
from lfx_diffbot.components.diffbot._shape import as_text, count_label, entities, limit_records


class DiffbotDqlQuery(Component):
    display_name = "Diffbot KG Query (DQL)"
    description = (
        "Run a raw Diffbot Query Language (DQL) query against the Knowledge Graph. Expects valid DQL; for experts. "
        "Prefer the Organization/Person/News search tools."
    )
    documentation = "https://docs.diffbot.com"
    icon = "database"
    name = "DiffbotDqlQuery"

    inputs = [
        SecretStrInput(name="api_key", display_name=TOKEN_FIELD_LABEL, required=True, info=TOKEN_INFO),
        MultilineInput(
            name="dql_query",
            display_name="DQL Query",
            info='A DQL query, e.g. type:Organization name:"Diffbot".',
            required=True,
            tool_mode=True,
        ),
        IntInput(name="max_results", display_name="Max Results", value=10, advanced=True, info="1 to 1000."),
        IntInput(
            name="offset",
            display_name="Offset",
            value=0,
            advanced=True,
            info="Number of results to skip. The API does not support this for type:Article queries.",
        ),
    ]

    outputs = [
        Output(display_name="Results", name="results", method="run_query"),
        Output(display_name="Table", name="dataframe", method="run_query_dataframe", tool_mode=False),
    ]

    def _pre_run_setup(self):
        reset_shared_results(self)

    async def run_query(self) -> list[Data]:
        query = (self.dql_query or "").strip()
        if not query:
            msg = "A DQL query is required."
            raise ValueError(msg)
        if len(query) > 10000:
            msg = "The DQL query is too long (max 10000 characters)."
            raise ValueError(msg)
        size = bounded_int(self.max_results, label="Max Results", minimum=1, maximum=1000, default=10)
        offset = bounded_int(self.offset, label="Offset", minimum=0, maximum=10000, default=0)
        token = require_token(self.api_key)

        async def fetch() -> tuple[list[Data], int, int]:
            async with diffbot_client(token) as client:
                response = await client.dql(query, size=size, from_=offset)
                items = require_list(response, "data")
            records = []
            for entity in entities(items):
                body = as_text(entity.get("text")) or ""
                label = as_text(entity.get("name")) or as_text(entity.get("title")) or ""
                text = "\n\n".join(x for x in (label, body) if x) or json.dumps(entity)[:500]
                records.append({**entity, "text": text})
            rows = limit_records(records)
            return rows, len(records), response.get("hits", len(records))

        rows, total, hits = await shared_result(self, (token, query, size, offset), fetch)
        if len(rows) < total:
            self.status = f"{count_label(len(rows), total, 'rows')}; {hits} hits"
        else:
            self.status = f"{len(rows)} of {hits} hits"
        return rows

    async def run_query_dataframe(self) -> DataFrame:
        return DataFrame(await self.run_query())
