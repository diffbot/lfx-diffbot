import json

import httpx
from lfx.schema.data import Data
from lfx.schema.dataframe import DataFrame
from lfx.schema.message import Message

from lfx_diffbot import (
    DiffbotDqlQuery,
    DiffbotExtract,
    DiffbotLlmAsk,
    DiffbotNewsSearch,
    DiffbotOrganizationSearch,
    DiffbotPersonSearch,
    DiffbotWebSearch,
)

from .conftest import TOKEN, sse_response

KG_ORG = {
    "hits": 1,
    "data": [
        {
            "entity": {
                "name": "Diffbot",
                "homepageUri": "https://diffbot.com",
                "summary": "Knowledge graph company.",
                "nbEmployees": 80,
                "location": {"city": {"name": "San Mateo"}, "country": {"name": "United States"}},
                "categories": [{"name": "Software"}],
                "extra": "dropped",
            },
            "score": 1,
        }
    ],
}


def _make(cls, **kwargs):
    return cls(api_key=TOKEN, **kwargs)


def _auth(req: httpx.Request) -> str:
    return req.headers.get("authorization", "") + req.url.query.decode()


async def test_web_search(diffbot_http):
    diffbot_http.routes["/api/v1/web_search"] = {
        "search_results": [{"score": 1, "pageUrl": "https://a.com", "title": "A", "content": "body", "date": None}]
    }
    comp = _make(DiffbotWebSearch, query="diffbot")
    rows = await comp.search_web()
    assert diffbot_http.last.url.host == "llm.diffbot.com"
    assert TOKEN in _auth(diffbot_http.last)
    assert rows[0].data["url"] == "https://a.com"
    assert "date" not in rows[0].data
    assert rows[0].data["text"] == "body"
    df = await comp.search_web_dataframe()
    assert isinstance(df, DataFrame)
    assert len(df) == 1


async def test_extract_markdown_and_clip(diffbot_http):
    diffbot_http.routes["/v3/analyze"] = {
        "objects": [{"title": "T", "pageUrl": "https://x.com", "content": "A" * 100, "humanLanguage": "en"}]
    }
    comp = _make(DiffbotExtract, url="x.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=0)
    msg = await comp.extract_markdown()
    assert isinstance(msg, Message)
    assert msg.text.startswith("# T\n\nSource: https://x.com")
    req = diffbot_http.last
    assert req.url.host == "api.diffbot.com"
    assert req.url.params["mode"] == "llm"
    data = await comp.extract_page()
    assert isinstance(data, Data)
    assert data.data["humanLanguage"] == "en"
    assert data.data["page_type"] == "analyze"

    clipped = _make(DiffbotExtract, url="x.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=10)
    assert len((await clipped.extract_markdown()).text) == 10


async def test_extract_article_has_no_llm_mode(diffbot_http):
    diffbot_http.routes["/v3/article"] = {"objects": [{"title": "T", "text": "body"}]}
    comp = _make(DiffbotExtract, url="https://x.com/a", page_type="article", fetch_timeout_ms=30000, max_characters=0)
    assert "body" in (await comp.extract_markdown()).text
    assert "mode" not in diffbot_http.last.url.params


async def _dql_case(diffbot_http, comp, method, expected_query):
    diffbot_http.routes["/kg/v3/dql"] = KG_ORG
    rows = await getattr(comp, method)()
    req = diffbot_http.last
    assert req.url.host == "kg.diffbot.com"
    assert req.url.path == "/kg/v3/dql"
    body = json.loads(req.content)
    assert body["query"] == expected_query
    assert "size" in body
    assert TOKEN in _auth(req) + req.content.decode()
    return rows


async def test_org_search(diffbot_http):
    kw = dict(
        org_name="Diffbot", homepage="", industry="", city="", country="", ownership="Any",
        min_employees=0, max_employees=0, min_revenue=0, max_revenue=0,
        max_results=10, offset=0, full_records=False,
    )  # fmt: skip
    rows = await _dql_case(
        diffbot_http, _make(DiffbotOrganizationSearch, **kw), "search_organizations", 'type:Organization name:"Diffbot"'
    )
    assert rows[0].data["name"] == "Diffbot"
    assert "extra" not in rows[0].data
    assert rows[0].data["location"] == {"city": "San Mateo", "country": "United States"}
    assert "San Mateo" in rows[0].data["text"]
    full = _make(DiffbotOrganizationSearch, **{**kw, "full_records": True})
    rows = await full.search_organizations()
    assert rows[0].data["extra"] == "dropped"
    df = await full.search_organizations_dataframe()
    assert len(df) == 1


async def test_person_search(diffbot_http):
    diffbot_http.routes["/kg/v3/dql"] = {
        "hits": 1,
        "data": [{"entity": {"name": "Ada", "employments": [{"title": "CEO", "employer": {"name": "X"}}]}}],
    }
    comp = _make(
        DiffbotPersonSearch,
        person_name="", employer="X", job_title="CEO", city="", country="",
        max_results=5, offset=0, full_records=False,
    )  # fmt: skip
    rows = await comp.search_people()
    assert json.loads(diffbot_http.last.content)["query"] == 'type:Person employments.{employer.name:"X" title:"CEO"}'
    assert rows[0].data["employments"] == [{"title": "CEO", "employer": "X"}]
    assert isinstance(await comp.search_people_dataframe(), DataFrame)


async def test_news_search(diffbot_http):
    diffbot_http.routes["/kg/v3/dql"] = {
        "hits": 1,
        "data": [{"entity": {"title": "T", "date": {"str": "d2026-01-01"}, "text": "b" * 5000, "pageUrl": "u"}}],
    }
    comp = _make(
        DiffbotNewsSearch,
        mentions="Diffbot", article_text="", article_title="", publisher="", language="Any", since="", until="",
        include_text=True, max_results=3, offset=2, full_records=False,
    )  # fmt: skip
    rows = await comp.search_news()
    body = json.loads(diffbot_http.last.content)
    assert body["query"] == 'type:Article tags.label:"Diffbot" sortBy:date'
    assert body["size"] == 3
    assert body["from"] == 2
    assert rows[0].data["date"] == "d2026-01-01"
    assert rows[0].data["text"].startswith("T")
    assert rows[0].data["text"].endswith("b" * 4000)
    assert "b" * 4001 not in rows[0].data["text"]
    assert isinstance(await comp.search_news_dataframe(), DataFrame)


async def test_dql_query(diffbot_http):
    comp = _make(DiffbotDqlQuery, dql_query=' type:Organization name:"Diffbot" ', max_results=1, offset=0)
    rows = await _dql_case(diffbot_http, comp, "run_query", 'type:Organization name:"Diffbot"')
    assert rows[0].data["text"] == "Diffbot"
    assert rows[0].data["homepageUri"] == "https://diffbot.com"
    assert comp.status == "1 of 1 hits"
    assert len(await comp.run_query_dataframe()) == 1


async def test_ask_streams(diffbot_http):
    diffbot_http.routes["/rag/v1/chat/completions"] = lambda r: sse_response("Hel", "lo")
    comp = _make(DiffbotLlmAsk, prompt="hi", system_prompt="be brief", json_schema="")
    msg = await comp.get_answer()
    assert msg.text == "Hello"
    req = diffbot_http.last
    assert req.url.host == "llm.diffbot.com"
    body = json.loads(req.content)
    assert body["messages"][0] == {"role": "system", "content": "be brief"}
    assert body["messages"][-1]["content"] == "hi"


async def test_ask_json_schema(diffbot_http):
    diffbot_http.routes["/rag/v1/chat/completions"] = lambda r: sse_response('{"a": 1}')
    schema = {"type": "object", "properties": {"a": {"type": "integer"}}}
    comp = _make(DiffbotLlmAsk, prompt="hi", system_prompt="", json_schema=json.dumps(schema))
    data = await comp.get_structured_answer()
    assert data.data == {"a": 1}
    assert "response_format" in json.loads(diffbot_http.last.content)
    assert json.loads((await comp.get_answer()).text) == {"a": 1}


async def test_extract_through_component_lifecycle(diffbot_http):
    diffbot_http.routes["/v3/analyze"] = {"objects": [{"title": "T", "pageUrl": "https://x.com", "content": "body"}]}
    comp = _make(DiffbotExtract, url="x.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=0)
    results, _artifacts = await comp._build_results()
    assert isinstance(results["data"], Data)
    assert isinstance(results["content"], Message)
