from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, IntInput, MessageTextInput, Output, SecretStrInput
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
from lfx_diffbot.components.diffbot._dql import build_person_query
from lfx_diffbot.components.diffbot._shape import count_label, entities_to_data


class DiffbotPersonSearch(Component):
    display_name = "Diffbot Person Search"
    description = "Find people in the Diffbot Knowledge Graph by name, employer, job title, or location. Returns current and past roles."
    documentation = "https://docs.diffbot.com"
    icon = "user"
    name = "DiffbotPersonSearch"

    inputs = [
        SecretStrInput(name="api_key", display_name=TOKEN_FIELD_LABEL, required=True, info=TOKEN_INFO),
        MessageTextInput(name="person_name", display_name="Person Name", info="Full name.", tool_mode=True),
        MessageTextInput(name="employer", display_name="Employer", info="Employer name.", tool_mode=True),
        MessageTextInput(name="job_title", display_name="Job Title", info="Job title.", tool_mode=True),
        MessageTextInput(name="city", display_name="City", info="City name.", tool_mode=True),
        MessageTextInput(
            name="country", display_name="Country", info="Country name, e.g. United States.", tool_mode=True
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
        Output(display_name="Results", name="results", method="search_people"),
        Output(display_name="Table", name="dataframe", method="search_people_dataframe", tool_mode=False),
    ]

    def _pre_run_setup(self):
        reset_shared_results(self)

    async def search_people(self) -> list[Data]:
        query = build_person_query(
            person_name=self.person_name,
            employer=self.employer,
            job_title=self.job_title,
            city=self.city,
            country=self.country,
        )
        size = bounded_int(self.max_results, label="Max Results", minimum=1, maximum=100, default=10)
        offset = bounded_int(self.offset, label="Offset", minimum=0, maximum=10000, default=0)
        full_records = bool(self.full_records)
        token = require_token(self.api_key)

        async def fetch() -> tuple[list[Data], int]:
            async with diffbot_client(token) as client:
                response = await client.dql(query, size=size, from_=offset)
                items = require_list(response, "data")
            return entities_to_data(
                items,
                "person",
                full_records=full_records,
                employer=self.employer or "",
                job_title=self.job_title or "",
            )

        rows, total = await shared_result(self, (token, query, size, offset, full_records), fetch)
        self.status = f"{count_label(len(rows), total)}\n{query}"
        return rows

    async def search_people_dataframe(self) -> DataFrame:
        return DataFrame(await self.search_people())
