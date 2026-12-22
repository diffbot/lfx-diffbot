import inspect
from pathlib import Path

import pytest
from lfx.custom.custom_component.component import Component
from lfx.io import SecretStrInput

import lfx_diffbot as pkg
from lfx_diffbot.components.diffbot import _client

EXPECTED = {
    "DiffbotWebSearch": {"query"},
    "DiffbotExtract": {"url", "page_type"},
    "DiffbotOrganizationSearch": {"org_name", "homepage", "industry", "city", "country", "ownership"},
    "DiffbotPersonSearch": {"person_name", "employer", "job_title", "city", "country"},
    "DiffbotNewsSearch": {
        "mentions",
        "article_text",
        "article_title",
        "publisher",
        "language",
        "since",
        "until",
    },
    "DiffbotDqlQuery": {"dql_query"},
    "DiffbotLlmAsk": {"prompt"},
}


def test_exactly_seven():
    assert set(pkg.__all__) - {"__version__"} == set(EXPECTED)


@pytest.mark.parametrize("cls_name", sorted(EXPECTED))
def test_component_shape(cls_name):
    cls = getattr(pkg, cls_name)
    assert cls.name == cls.__name__ == cls_name
    comp = cls()
    node = comp.to_frontend_node()
    assert node["data"]["node"]["template"]["api_key"]

    inputs = {i.name: i for i in cls.inputs}
    api = inputs["api_key"]
    assert isinstance(api, SecretStrInput)
    assert api.required
    assert not getattr(api, "tool_mode", False)
    assert {n for n, i in inputs.items() if getattr(i, "tool_mode", False)} == EXPECTED[cls_name]
    assert not set(inputs) & set(dir(Component))

    tool_outputs = [o for o in cls.outputs if o.tool_mode]
    assert len(tool_outputs) == 1
    for out in cls.outputs:
        method = getattr(cls, out.method)
        assert inspect.iscoroutinefunction(method)


def test_no_env_or_credentials_access():
    src_dir = Path(_client.__file__).parent
    for path in src_dir.glob("*.py"):
        text = path.read_text()
        assert "resolve_token" not in text, path
        assert "os.environ" not in text, path
        assert "getenv" not in text, path
        assert ".diffbot/credentials" not in text, path
