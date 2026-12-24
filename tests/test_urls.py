import pytest

from lfx_diffbot import DiffbotExtract
from lfx_diffbot.components.diffbot.extract import _validate_url

from .conftest import TOKEN


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HTTPS://a.com", "https://a.com"),
        ("httpbin.org/get", "https://httpbin.org/get"),
        ("a.com/?r=https://b.com", "https://a.com/?r=https://b.com"),
        ("a.com:8080/x", "https://a.com:8080/x"),
        ("  http://A.com/Path  ", "http://A.com/Path"),
        ("https://93.184.215.14/", "https://93.184.215.14/"),
        ("http://0x5db8d70e/", "http://0x5db8d70e/"),  # 93.184.215.14
        ("http://[::ffff:93.184.215.14]/", "http://[::ffff:93.184.215.14]/"),
        ("1e100.net", "https://1e100.net"),  # a host name, not a number
    ],
)
def test_accepted(raw, expected):
    assert _validate_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "file:/etc/passwd",
        "javascript:alert(1)",
        "mailto:a@b.c",
        "ftp://a.com",
        "https://",
        "https://[::1",
        "https://a.com:99999/",
        "https://a.com/\x00",
        "https://a.com/a b",
        "https://u:p@a.com/",
        "http://localhost/",
        "http://LOCALHOST./",
        "http://169.254.169.254/",
        "http://10.0.0.1/",
        "http://[::1]/",
        # Shorthand IPv4 forms of loopback, private, and link-local addresses.
        "127.1",
        "127.1:8080/x",
        "http://127.0.1./",
        "2130706433",
        "http://0x7f000001/",
        "http://0x7f.1/",
        "http://017700000001/",
        "http://10.1/",
        "http://0xa9fea9fe/",
        "http://0/",
        # IPv4-mapped IPv6.
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:7f00:1]/",
        "http://[::ffff:10.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "https://a.com/" + "x" * 2048,
    ],
)
async def test_rejected_without_a_request(diffbot_http, raw):
    comp = DiffbotExtract(api_key=TOKEN, url=raw, page_type="analyze", fetch_timeout_ms=30000, max_characters=0)
    with pytest.raises(ValueError, match="URL"):
        await comp.extract_markdown()
    assert diffbot_http.requests == []


async def test_final_url_is_sent(diffbot_http):
    diffbot_http.routes["/v3/analyze"] = {"objects": [{"content": "body"}]}
    comp = DiffbotExtract(
        api_key=TOKEN, url="HTTPS://a.com", page_type="analyze", fetch_timeout_ms=30000, max_characters=0
    )
    assert (await comp.extract_page()).data["url"] == "https://a.com"
    assert diffbot_http.last.url.params["url"] == "https://a.com"
