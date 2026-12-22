import logging

import httpx
import pytest

from lfx_diffbot import DiffbotDqlQuery, DiffbotExtract, DiffbotWebSearch

from .conftest import TOKEN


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
