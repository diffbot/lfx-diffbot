"""Seven real API calls. One result per Knowledge Graph call: each record costs credits."""

import json
import os

import pytest

from lfx_diffbot import (
    DiffbotExtract,
    DiffbotLlmAsk,
    DiffbotNewsSearch,
    DiffbotOrganizationSearch,
    DiffbotPersonSearch,
    DiffbotWebSearch,
)

pytestmark = pytest.mark.live


@pytest.fixture
def token():
    value = os.environ.get("DIFFBOT_API_TOKEN", "").strip()
    if not value:
        pytest.fail("DIFFBOT_API_TOKEN is not set; live tests need a real token.", pytrace=False)
    return value


def _ask(token, prompt, json_schema=""):
    return DiffbotLlmAsk(api_key=token, prompt=prompt, system_prompt="", json_schema=json_schema)


async def test_web_search(token):
    comp = DiffbotWebSearch(
        api_key=token, query="Diffbot knowledge graph", max_results=3, snippet_length="long", max_tokens=0
    )
    rows = await comp.search_web()
    assert any(r.data.get("url") and r.data.get("text") for r in rows)


async def test_extract(token):
    comp = DiffbotExtract(
        api_key=token, url="https://www.diffbot.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=20000
    )
    text = (await comp.extract_markdown()).text
    body = text.split("Source:", 1)[1].split("\n", 1)[1].strip()
    assert len(body) >= 200
    assert not body.startswith("{")


async def test_organization_search(token):
    comp = DiffbotOrganizationSearch(
        api_key=token, org_name="", homepage="https://www.diffbot.com/", industry="", city="", country="",
        ownership="Any", min_employees=0, max_employees=0, min_revenue=0, max_revenue=0, max_results=1, offset=0,
        full_records=False,
    )  # fmt: skip
    rows = await comp.search_organizations()
    assert len(rows) == 1
    assert "diffbot.com" in rows[0].data["homepageUri"]


async def test_person_search(token):
    comp = DiffbotPersonSearch(
        api_key=token, person_name="", employer="Microsoft", job_title="Software Engineer", city="", country="",
        max_results=1, offset=0, full_records=False,
    )  # fmt: skip
    rows = await comp.search_people()
    assert len(rows) == 1
    assert rows[0].data["name"]
    assert rows[0].data["employments"]


async def test_news_search(token):
    comp = DiffbotNewsSearch(
        api_key=token, mentions="Microsoft", article_text="", article_title="", publisher="", language="Any",
        since="", until="", include_text=False, max_results=1, full_records=False,
    )  # fmt: skip
    rows = await comp.search_news()
    assert len(rows) == 1
    assert rows[0].data["title"]
    assert rows[0].data["pageUrl"]


async def test_ask(token):
    text = (await _ask(token, "In one sentence, what is Diffbot?").get_answer()).text
    assert text.strip()
    assert "<think>" not in text


async def test_ask_structured(token):
    schema = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
    comp = _ask(token, "In one sentence, what is Diffbot?", json.dumps(schema))
    answer = (await comp.get_structured_answer()).data["answer"]
    assert isinstance(answer, str) and answer.strip()
