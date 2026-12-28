import logging

import diffbot
import httpx
import pytest

from lfx_diffbot import (
    DiffbotDqlQuery,
    DiffbotExtract,
    DiffbotLlmAsk,
    DiffbotOrganizationSearch,
    DiffbotPersonSearch,
    DiffbotWebSearch,
)

from .conftest import CLIENT_PATH, TOKEN, sse_response


def _web(token=TOKEN):
    return DiffbotWebSearch(api_key=token, query="q", max_results=5, snippet_length="long", max_tokens=0)


@pytest.mark.parametrize("token", ["", "   ", None])
async def test_missing_token(diffbot_http, token):
    with pytest.raises(ValueError, match="Diffbot API Token"):
        await _web(token).search_web()
    assert diffbot_http.requests == []


async def test_no_env_fallback(diffbot_http, monkeypatch):
    monkeypatch.setenv("DIFFBOT_API_TOKEN", TOKEN)
    with pytest.raises(ValueError, match="Diffbot API Token"):
        await _web("").search_web()
    assert diffbot_http.requests == []


async def test_auth_error_redacted(diffbot_http, caplog):
    diffbot_http.handler = lambda r: httpx.Response(401, json={"error": f"bad {TOKEN}"})
    with caplog.at_level(logging.DEBUG), pytest.raises(ValueError, match="Diffbot API Token") as info:
        await _web().search_web()
    assert TOKEN not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__
    assert TOKEN not in caplog.text


async def test_rate_limit(diffbot_http):
    diffbot_http.handler = lambda r: httpx.Response(429, headers={"Retry-After": "7"}, json={})
    with pytest.raises(ValueError, match="rate limit") as info:
        await _web().search_web()
    assert "7" in str(info.value)


async def test_extraction_error(diffbot_http):
    diffbot_http.routes["/v3/analyze"] = {"errorCode": 500, "error": "Could not download page"}
    comp = DiffbotExtract(api_key=TOKEN, url="x.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=0)
    with pytest.raises(ValueError, match="could not extract"):
        await comp.extract_markdown()


async def test_connect_error_has_no_url_or_token(diffbot_http):
    def boom(request):
        raise httpx.ConnectError("boom", request=request)

    diffbot_http.handler = boom
    with pytest.raises(ValueError, match="Could not reach Diffbot") as info:
        await _web().search_web()
    assert TOKEN not in str(info.value)
    assert "diffbot.com" not in str(info.value)


async def test_server_error_body_redacted(diffbot_http):
    diffbot_http.handler = lambda r: httpx.Response(500, text=f"oops {TOKEN}")
    comp = DiffbotDqlQuery(api_key=TOKEN, dql_query="type:Organization", max_results=1, offset=0)
    with pytest.raises(ValueError, match="API error 500") as info:
        await comp.run_query()
    assert TOKEN not in str(info.value)


async def test_validation_errors_make_no_request(diffbot_http):
    comp = DiffbotWebSearch(api_key=TOKEN, query="  ", max_results=5, snippet_length="long", max_tokens=0)
    with pytest.raises(ValueError, match="query"):
        await comp.search_web()
    assert diffbot_http.requests == []


def _dql():
    return DiffbotDqlQuery(api_key=TOKEN, dql_query="type:Organization", max_results=1, offset=0)


def _extract():
    return DiffbotExtract(api_key=TOKEN, url="x.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=0)


def _ask():
    return DiffbotLlmAsk(api_key=TOKEN, prompt="hi", system_prompt="", json_schema="")


CALLS = [(_web, "search_web"), (_dql, "run_query"), (_extract, "extract_markdown")]


@pytest.mark.parametrize(("make", "method"), CALLS[:2])
async def test_missing_list_raises_but_empty_list_does_not(diffbot_http, make, method):
    diffbot_http.handler = lambda r: httpx.Response(200, json={"error": f"nope {TOKEN}"})
    with pytest.raises(ValueError, match="unexpected response.*nope") as info:
        await getattr(make(), method)()
    assert TOKEN not in str(info.value)
    diffbot_http.handler = lambda r: httpx.Response(200, json={"data": [], "search_results": []})
    assert await getattr(make(), method)() == []


@pytest.mark.parametrize(("make", "method"), CALLS)
@pytest.mark.parametrize(
    ("body", "message"),
    [(b"<html>oops</html>", "not valid JSON"), (b"null", "unexpected response"), (b"5", "unexpected response")],
)
async def test_bad_bodies(diffbot_http, make, method, body, message):
    diffbot_http.handler = lambda r: httpx.Response(200, content=body)
    with pytest.raises(ValueError, match=message) as info:
        await getattr(make(), method)()
    assert TOKEN not in str(info.value)


@pytest.mark.parametrize("body", [b"", b'data: {"error": "boom"}\n\ndata: [DONE]\n'])
async def test_empty_answer_raises(diffbot_http, body):
    diffbot_http.handler = lambda r: httpx.Response(200, content=body)
    with pytest.raises(ValueError, match="empty answer"):
        await _ask().get_answer()


async def test_think_blocks_are_removed(diffbot_http):
    diffbot_http.handler = lambda r: sse_response("<think>hmm", "\nstill</think>\n\n", "Yes.")
    assert (await _ask().get_answer()).text == "Yes."


@pytest.mark.parametrize("line", [b"data: null\n", b"data: 5\n", b'data: {"choices": [null]}\n'])
async def test_bad_stream_chunk(diffbot_http, line):
    diffbot_http.handler = lambda r: httpx.Response(200, content=line)
    for method in ("get_answer", "get_structured_answer"):
        with pytest.raises(ValueError, match="unexpected response"):
            await getattr(_ask(), method)()


async def test_bad_entities_and_field_types(diffbot_http):
    bad = {"name": 5, "summary": ["x"], "categories": "Software", "employments": 3, "location": {"city": {"name": 1}}}
    diffbot_http.routes["/kg/v3/dql"] = {"data": [None, {"entity": None}, 7, {"entity": bad}]}
    org = DiffbotOrganizationSearch(
        api_key=TOKEN, org_name="a", homepage="", industry="", city="", country="", ownership="Any",
        min_employees=0, max_employees=0, min_revenue=0, max_revenue=0, max_results=5, offset=0, full_records=False,
    )  # fmt: skip
    person = DiffbotPersonSearch(
        api_key=TOKEN, person_name="a", employer="", job_title="", city="", country="",
        max_results=5, offset=0, full_records=False,
    )  # fmt: skip
    assert len(await org.search_organizations()) == 1
    assert len(await person.search_people()) == 1
    assert len(await _dql().run_query()) == 1


async def test_overlong_query(diffbot_http):
    comp = DiffbotWebSearch(api_key=TOKEN, query="q" * 70_000, max_results=5, snippet_length="long", max_tokens=0)
    with pytest.raises(ValueError, match="too long") as info:
        await comp.search_web()
    assert TOKEN not in str(info.value)


@pytest.mark.parametrize("body", [{"message": "bad " * 20_000}, {"other": f"{'y' * 190}{TOKEN}"}])
async def test_error_text_is_single_prefixed_and_capped(diffbot_http, body):
    diffbot_http.handler = lambda r: httpx.Response(500, json=body)
    with pytest.raises(ValueError) as info:
        await _dql().run_query()
    text = str(info.value)
    assert text.count("Diffbot API error") == 1
    assert len(text) <= 1000
    assert TOKEN[:6] not in text


async def test_timeout_is_tried_twice(diffbot_http, monkeypatch):
    seen = []

    def client(**kwargs):
        seen.append(kwargs)
        return diffbot.DiffbotAsync(**kwargs, transport=httpx.MockTransport(diffbot_http))

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    monkeypatch.setattr(CLIENT_PATH, client)
    diffbot_http.handler = slow
    with pytest.raises(ValueError, match="did not respond"):
        await _web().search_web()
    assert len(diffbot_http.requests) == 2
    assert seen[0]["timeout"] == 60


@pytest.mark.parametrize("token", ["\u201cabc123\u201d", "abc 123", "abc\n123", "abc\x00123"])
async def test_malformed_token_is_rejected_without_echo(diffbot_http, token):
    with pytest.raises(ValueError, match="Diffbot API Token") as info:
        await _web(token).search_web()
    assert "abc" not in str(info.value)
    assert diffbot_http.requests == []
