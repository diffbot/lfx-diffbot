import os

import pytest

from lfx_diffbot import (
    DiffbotDqlQuery,
    DiffbotExtract,
    DiffbotLlmAsk,
    DiffbotOrganizationSearch,
    DiffbotWebSearch,
)

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get("DIFFBOT_API_TOKEN"), reason="DIFFBOT_API_TOKEN not set"),
]


@pytest.fixture
def token():
    return os.environ["DIFFBOT_API_TOKEN"]


async def test_web_search(token):
    comp = DiffbotWebSearch(
        api_key=token, query="Diffbot knowledge graph", max_results=3, snippet_length="long", max_tokens=0
    )
    assert await comp.search_web()


async def test_extract(token):
    comp = DiffbotExtract(
        api_key=token, url="https://www.diffbot.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=0
    )
    assert (await comp.extract_markdown()).text


async def test_org_search(token):
    comp = DiffbotOrganizationSearch(
        api_key=token, org_name="Diffbot", homepage="", industry="", city="", country="", ownership="Any",
        min_employees=0, max_employees=0, min_revenue=0, max_revenue=0, max_results=1, offset=0, full_records=False,
    )  # fmt: skip
    assert await comp.search_organizations()


async def test_dql(token):
    comp = DiffbotDqlQuery(api_key=token, dql_query='type:Organization name:"Diffbot"', max_results=1, offset=0)
    assert await comp.run_query()


async def test_ask(token):
    comp = DiffbotLlmAsk(api_key=token, prompt="In one sentence, what is Diffbot?", system_prompt="", json_schema="")
    assert (await comp.get_answer()).text
