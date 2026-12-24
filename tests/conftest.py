import json

import diffbot
import httpx
import pytest

TOKEN = "test-token-abc123"
CLIENT_PATH = "lfx_diffbot.components.diffbot._client.DiffbotAsync"


class Recorder:
    """Mock transport handler: ``routes`` maps a URL path to a dict/callable/httpx.Response."""

    def __init__(self):
        self.routes: dict = {}
        self.requests: list[httpx.Request] = []
        self.handler = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.handler:
            return self.handler(request)
        route = self.routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, json={"error": "no route"})
        if callable(route):
            return route(request)
        if isinstance(route, httpx.Response):
            return route
        return httpx.Response(200, json=route)

    @property
    def last(self) -> httpx.Request:
        return self.requests[-1]


@pytest.fixture
def diffbot_http(monkeypatch):
    rec = Recorder()

    def client(**kwargs):
        # Override the component's retry policy so error tests send one request and do not sleep.
        return diffbot.DiffbotAsync(**{**kwargs, "transport": httpx.MockTransport(rec), "retry": False})

    monkeypatch.setattr(CLIENT_PATH, client)
    return rec


def sse_body(*chunks: str) -> bytes:
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n" for c in chunks]
    return ("\n".join([*lines, "data: [DONE]\n"])).encode()


def sse_response(*chunks: str) -> httpx.Response:
    return httpx.Response(200, content=sse_body(*chunks), headers={"content-type": "text/event-stream"})
