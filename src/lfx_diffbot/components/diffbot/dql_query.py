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
    require_token,
)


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
        IntInput(name="offset", display_name="Offset", value=0, advanced=True, info="Number of results to skip."),
    ]

    outputs = [
        Output(display_name="Results", name="results", method="run_query"),
        Output(display_name="Table", name="dataframe", method="run_query_dataframe", tool_mode=False),
    ]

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
        async with diffbot_client(require_token(self.api_key)) as client:
            response = await client.dql(query, size=size, from_=offset)
        rows = []
        for item in response.get("data") or []:
            entity = item.get("entity", item) if isinstance(item, dict) else {}
            body = entity.get("text") if isinstance(entity.get("text"), str) else ""
            label = entity.get("name") or entity.get("title") or ""
            text = "\n\n".join(x for x in (label, body) if x) or json.dumps(entity)[:500]
            rows.append(Data(data={**entity, "text": text}))
        self.status = f"{len(rows)} of {response.get('hits', len(rows))} hits"
        return rows

    async def run_query_dataframe(self) -> DataFrame:
        return DataFrame(await self.run_query())
