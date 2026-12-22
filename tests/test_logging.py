import logging

from lfx_diffbot import DiffbotDqlQuery, DiffbotExtract
from lfx_diffbot.components.diffbot._client import _TokenRedactingFilter, install_token_redacting_filter

from .conftest import TOKEN


def _remove_filters():
    lg = logging.getLogger("httpx")
    for f in list(lg.filters):
        if isinstance(f, _TokenRedactingFilter):
            lg.removeFilter(f)


def test_filter_is_idempotent():
    install_token_redacting_filter()
    install_token_redacting_filter()
    assert sum(isinstance(f, _TokenRedactingFilter) for f in logging.getLogger("httpx").filters) == 1


def test_httpx_info_url_token_redacted(caplog):
    install_token_redacting_filter()
    url = f"https://api.diffbot.com/v3/analyze?token={TOKEN}&url=x.com"
    with caplog.at_level(logging.INFO, logger="httpx"):
        logging.getLogger("httpx").info('HTTP Request: %s %s "%s"', "GET", url, "HTTP/1.1 200 OK")
    recs = [r for r in caplog.records if r.name == "httpx"]
    assert recs
    assert "token=***" in recs[0].getMessage()
    for r in recs:
        assert TOKEN not in r.getMessage()
        assert TOKEN not in str(r.msg)
        assert TOKEN not in repr(r.args)
    assert TOKEN not in caplog.text


def test_token_first_and_quoted_variants():
    f = _TokenRedactingFilter()
    for msg in (f"GET /x?token={TOKEN}", f'"/x?a=1&token={TOKEN}" 200', f"?token={TOKEN}&size=1"):
        rec = logging.LogRecord("httpx", logging.INFO, __file__, 1, msg, None, None)
        f.filter(rec)
        assert TOKEN not in rec.getMessage()
        assert "token=***" in rec.getMessage()


async def test_extract_run_redacts_httpx_logs(diffbot_http, caplog):
    _remove_filters()
    diffbot_http.routes["/v3/analyze"] = {"objects": [{"title": "T", "content": "b"}]}
    comp = DiffbotExtract(api_key=TOKEN, url="x.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=0)
    with caplog.at_level(logging.INFO, logger="httpx"):
        await comp.extract_markdown()
    assert TOKEN not in caplog.text
    assert "token=***" in caplog.text
    for r in caplog.records:
        assert TOKEN not in r.getMessage()


async def test_dql_run_redacts_httpx_logs(diffbot_http, caplog):
    _remove_filters()
    diffbot_http.routes["/kg/v3/dql"] = {"hits": 0, "data": []}
    comp = DiffbotDqlQuery(api_key=TOKEN, dql_query="type:Organization name:Diffbot", size=1)
    with caplog.at_level(logging.INFO, logger="httpx"):
        await comp.run_query()
    assert TOKEN not in caplog.text
    assert "token=***" in caplog.text
    for r in caplog.records:
        assert TOKEN not in r.getMessage()
