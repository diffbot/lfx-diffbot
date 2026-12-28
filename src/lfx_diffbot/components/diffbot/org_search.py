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
from lfx_diffbot.components.diffbot._dql import OWNERSHIP_OPTIONS, build_organization_query
from lfx_diffbot.components.diffbot._shape import count_label, entities_to_data


class DiffbotOrganizationSearch(Component):
    display_name = "Diffbot Organization Search"
    description = "Find companies in the Diffbot Knowledge Graph by name, website, industry, location, size, revenue, or public/private status. Returns firmographics."
    documentation = "https://docs.diffbot.com"
    icon = "building-2"
    name = "DiffbotOrganizationSearch"

    inputs = [
        SecretStrInput(name="api_key", display_name=TOKEN_FIELD_LABEL, required=True, info=TOKEN_INFO),
        MessageTextInput(name="org_name", display_name="Organization Name", info="Company name.", tool_mode=True),
        MessageTextInput(
            name="homepage", display_name="Homepage", info="Company website, e.g. diffbot.com.", tool_mode=True
        ),
        MessageTextInput(name="industry", display_name="Industry", info="Industry or category name.", tool_mode=True),
        MessageTextInput(name="city", display_name="City", info="City name.", tool_mode=True),
        MessageTextInput(
            name="country", display_name="Country", info="Country name, e.g. United States.", tool_mode=True
        ),
        DropdownInput(
            name="ownership",
            display_name="Ownership",
            options=OWNERSHIP_OPTIONS,
            value="Any",
            info="Filter by public or private companies.",
            tool_mode=True,
        ),
        IntInput(name="min_employees", display_name="Min Employees", value=0, advanced=True, info="0 means unset."),
        IntInput(name="max_employees", display_name="Max Employees", value=0, advanced=True, info="0 means unset."),
        IntInput(name="min_revenue", display_name="Min Revenue (USD)", value=0, advanced=True, info="0 means unset."),
        IntInput(name="max_revenue", display_name="Max Revenue (USD)", value=0, advanced=True, info="0 means unset."),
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
        Output(display_name="Results", name="results", method="search_organizations"),
        Output(display_name="Table", name="dataframe", method="search_organizations_dataframe", tool_mode=False),
    ]

    def _pre_run_setup(self):
        reset_shared_results(self)

    async def search_organizations(self) -> list[Data]:
        query = build_organization_query(
            org_name=self.org_name,
            homepage=self.homepage,
            industry=self.industry,
            city=self.city,
            country=self.country,
            ownership=self.ownership,
            min_employees=self.min_employees,
            max_employees=self.max_employees,
            min_revenue=self.min_revenue,
            max_revenue=self.max_revenue,
        )
        size = bounded_int(self.max_results, label="Max Results", minimum=1, maximum=100, default=10)
        offset = bounded_int(self.offset, label="Offset", minimum=0, maximum=10000, default=0)
        full_records = bool(self.full_records)
        token = require_token(self.api_key)

        async def fetch() -> tuple[list[Data], int]:
            async with diffbot_client(token) as client:
                response = await client.dql(query, size=size, from_=offset)
                items = require_list(response, "data")
            return entities_to_data(items, "organization", full_records=full_records)

        rows, total = await shared_result(self, (token, query, size, offset, full_records), fetch)
        self.status = f"{count_label(len(rows), total)}\n{query}"
        return rows

    async def search_organizations_dataframe(self) -> DataFrame:
        return DataFrame(await self.search_organizations())
