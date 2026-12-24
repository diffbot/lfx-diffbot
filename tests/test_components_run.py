import json
from datetime import date

import httpx
import pytest
from lfx.base.tools.component_tool import ComponentToolkit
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
        include_text=True, max_results=3, full_records=False,
    )  # fmt: skip
    rows = await comp.search_news()
    body = json.loads(diffbot_http.last.content)
    assert body["query"] == 'type:Article tags.label:"Diffbot" sortBy:date'
    assert body["size"] == 3
    assert "from" not in body
    assert rows[0].data["date"] == "2026-01-01"
    assert rows[0].data["text"].startswith("T")
    assert rows[0].data["text"].endswith("b" * 3989 + "[truncated]")
    assert "b" * 3990 not in rows[0].data["text"]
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


ORG_KWARGS = dict(
    org_name="Diffbot", homepage="", industry="", city="", country="", ownership="Any",
    min_employees=0, max_employees=0, min_revenue=0, max_revenue=0,
    max_results=10, offset=0, full_records=False,
)  # fmt: skip
PERSON_KWARGS = dict(
    person_name="", employer="Acme", job_title="CTO", city="", country="",
    max_results=5, offset=0, full_records=False,
)  # fmt: skip
NEWS_KWARGS = dict(
    mentions="Diffbot", article_text="", article_title="", publisher="", language="Any", since="", until="",
    include_text=False, max_results=3, full_records=False,
)  # fmt: skip
EXTRACT_KWARGS = dict(url="x.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=20_000)
WEB_KWARGS = dict(query="q", max_results=5, snippet_length="long", max_tokens=0)
SCHEMA = json.dumps({"type": "object", "properties": {"a": {"type": "integer"}}})


@pytest.mark.parametrize(
    ("dates", "archived"),
    [
        ({"since": "2020-01-01"}, True),
        ({"until": "2025-12-01"}, True),
        ({"since": "2026-01-02", "until": "2026-06-01"}, True),
        ({"since": "2026-05-01"}, False),
        ({"until": "2026-06-01"}, False),
        ({}, False),
    ],
)
async def test_news_search_archive(diffbot_http, monkeypatch, dates, archived):
    monkeypatch.setattr("lfx_diffbot.components.diffbot._dql.today", lambda: date(2026, 7, 1))
    diffbot_http.routes["/kg/v3/dql"] = {"data": [], "rewrites": [{"reason": "Added a date bound."}]}
    comp = _make(DiffbotNewsSearch, **{**NEWS_KWARGS, **dates})
    assert await comp.search_news() == []
    req = diffbot_http.last
    assert req.url.params.get("searchArchive") == ("1" if archived else None)
    assert req.url.params["token"] == TOKEN
    assert json.loads(req.content)["size"] == 3
    assert "Added a date bound." in comp.status


@pytest.mark.parametrize(
    ("cls", "kwargs"),
    [
        (DiffbotWebSearch, WEB_KWARGS),
        (DiffbotExtract, EXTRACT_KWARGS),
        (DiffbotOrganizationSearch, ORG_KWARGS),
        (DiffbotPersonSearch, PERSON_KWARGS),
        (DiffbotNewsSearch, NEWS_KWARGS),
        (DiffbotDqlQuery, dict(dql_query="type:Organization", max_results=1, offset=0)),
        (DiffbotLlmAsk, dict(prompt="hi", system_prompt="", json_schema=SCHEMA)),
    ],
)
async def test_one_request_per_run(diffbot_http, cls, kwargs):
    diffbot_http.routes.update(
        {
            "/api/v1/web_search": {"search_results": [{"content": "c"}]},
            "/v3/analyze": {"objects": [{"content": "body"}]},
            "/kg/v3/dql": KG_ORG,
            "/rag/v1/chat/completions": lambda r: sse_response('{"a": 1}'),
        }
    )
    comp = _make(cls, **kwargs)
    results, _artifacts = await comp._build_results()
    assert len(results) >= 2
    assert len(diffbot_http.requests) == 1
    comp.reset_all_output_values()  # lfx also caches Output.value; a later run must still ask again
    await comp._build_results()
    assert len(diffbot_http.requests) == 2
    await _make(cls, **kwargs)._build_results()
    assert len(diffbot_http.requests) == 3


async def test_ask_without_schema_sends_two_different_requests(diffbot_http):
    diffbot_http.routes["/rag/v1/chat/completions"] = lambda r: sse_response('{"a": 1}')
    await _make(DiffbotLlmAsk, prompt="hi", system_prompt="", json_schema="")._build_results()
    bodies = [json.loads(r.content) for r in diffbot_http.requests]
    assert ["response_format" in b for b in bodies] == [False, True]


async def test_product_extract_as_tool_keeps_structured_fields(diffbot_http):
    diffbot_http.routes["/v3/product"] = {
        "objects": [
            {
                "title": "Widget",
                "pageUrl": "https://x.com/w",
                "offerPrice": "$9.99",
                "brand": "Acme",
                "text": "A fine widget.",
                "html": "<p>SECRETHTML</p>",
                "discussion": {"posts": [{"html": "<b>SECRETHTML</b>"}]},
            },
            {"title": "Second widget", "text": "Another one."},
        ]
    }
    comp = _make(DiffbotExtract, **{**EXTRACT_KWARGS, "page_type": "product"})
    (tool,) = ComponentToolkit(component=comp).get_tools()
    out = str(await tool.ainvoke({"url": "x.com/w", "page_type": "product"}))
    assert "$9.99" in out
    assert "Acme" in out
    assert out.count("A fine widget.") == 1
    assert "SECRETHTML" not in out
    assert "Second widget" in out

    small = _make(DiffbotExtract, **{**EXTRACT_KWARGS, "page_type": "product", "max_characters": 260})
    text = (await small.extract_markdown()).text
    assert len(text) <= 260
    assert text.endswith("[1 more object(s) left out]")


@pytest.mark.parametrize(
    ("obj", "expected"),
    [
        ({"content": {"not": "text"}, "text": "usable"}, "usable"),
        ({"html": "<p>SECRETHTML</p>", "offerPrice": "$1"}, "$1"),
    ],
)
async def test_extract_body_is_first_string_and_never_html(diffbot_http, obj, expected):
    diffbot_http.routes["/v3/analyze"] = {"objects": [obj]}
    text = (await _make(DiffbotExtract, **EXTRACT_KWARGS).extract_markdown()).text
    assert expected in text
    assert "SECRETHTML" not in text


async def test_extract_default_cap(diffbot_http):
    diffbot_http.routes["/v3/analyze"] = {"objects": [{"title": "T", "content": "A" * 50_000}]}
    kwargs = {k: v for k, v in EXTRACT_KWARGS.items() if k != "max_characters"}
    text = (await _make(DiffbotExtract, **kwargs).extract_markdown()).text
    assert len(text) == 20_000
    assert text.endswith("[truncated]")
    uncapped = await _make(DiffbotExtract, **{**kwargs, "max_characters": 0}).extract_markdown()
    assert len(uncapped.text) > 50_000


@pytest.mark.parametrize(
    ("cls", "kwargs", "method"),
    [
        (DiffbotDqlQuery, dict(dql_query="type:Organization", max_results=1000, offset=0), "run_query"),
        (DiffbotOrganizationSearch, {**ORG_KWARGS, "full_records": True}, "search_organizations"),
    ],
)
async def test_untrimmed_records_are_limited(diffbot_http, cls, kwargs, method):
    entity = {"name": "n", "facts": ["x" * 50_000]}
    diffbot_http.routes["/kg/v3/dql"] = {"hits": 1000, "data": [{"entity": entity}] * 1000}
    comp = _make(cls, **kwargs)
    rows = await getattr(comp, method)()
    assert 1 <= len(rows) < 1000
    assert len(rows[0].data["facts"][0]) == 4000
    assert sum(len(json.dumps(r.data)) for r in rows) <= 100_000
    assert f"showing {len(rows)} of 1000" in comp.status

    diffbot_http.routes["/kg/v3/dql"] = {"data": [{"entity": {"facts": ["x" * 4000] * 100}}]}
    assert len(await getattr(_make(cls, **kwargs), method)()) == 1


async def test_compact_summaries_are_clipped(diffbot_http):
    diffbot_http.routes["/kg/v3/dql"] = {"data": [{"entity": {"name": "n", "summary": "s" * 9000}}]}
    for cls, kwargs, method in (
        (DiffbotPersonSearch, PERSON_KWARGS, "search_people"),
        (DiffbotNewsSearch, NEWS_KWARGS, "search_news"),
    ):
        rows = await getattr(_make(cls, **kwargs), method)()
        assert len(rows[0].data["summary"]) == 500


async def test_result_content(diffbot_http):
    diffbot_http.routes["/api/v1/web_search"] = {"search_results": [{"content": "body"}]}
    rows = await _make(DiffbotWebSearch, **WEB_KWARGS).search_web()
    assert rows[0].data == {"text": "body"}

    article = {"title": "T", "date": {"str": "d2026-12-01T10:00"}, "text": "Body text. " * 100}
    diffbot_http.routes["/kg/v3/dql"] = {"data": [{"entity": article}]}
    rows = await _make(DiffbotNewsSearch, **NEWS_KWARGS).search_news()
    assert rows[0].data["date"] == "2026-12-01T10:00"
    assert rows[0].data["summary"].startswith("Body text.")
    assert len(rows[0].data["summary"]) <= 500
    assert "Body text." in rows[0].data["text"]

    jobs = [{"title": f"Director {i}", "employer": {"name": "Other"}} for i in range(3)]
    jobs.append({"title": "Advisor", "employer": {"name": "Acme Corp"}})
    jobs.append({"title": "CTO", "employer": {"name": "Acme Corp"}})
    diffbot_http.routes["/kg/v3/dql"] = {"data": [{"entity": {"name": "Ada", "employments": jobs}}]}
    for full_records in (False, True):
        rows = await _make(DiffbotPersonSearch, **{**PERSON_KWARGS, "full_records": full_records}).search_people()
        assert "CTO at Acme Corp" in rows[0].data["text"]
    rows = await _make(DiffbotPersonSearch, **PERSON_KWARGS).search_people()
    assert [j["title"] for j in rows[0].data["employments"]] == ["CTO", "Advisor", "Director 0"]


async def test_empty_schema_is_no_schema(diffbot_http):
    diffbot_http.routes["/rag/v1/chat/completions"] = lambda r: sse_response('{"a": 1}')
    for schema in ("{}", ""):
        await _make(DiffbotLlmAsk, prompt="hi", system_prompt="", json_schema=schema).get_answer()
        await _make(DiffbotLlmAsk, prompt="hi", system_prompt="", json_schema=schema).get_structured_answer()
    bodies = [json.loads(r.content) for r in diffbot_http.requests]
    assert bodies[0] == bodies[2]
    assert "response_format" not in bodies[0]
    assert bodies[1] == bodies[3]
