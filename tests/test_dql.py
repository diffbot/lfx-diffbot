import pytest

from lfx_diffbot.components.diffbot._client import bounded_int
from lfx_diffbot.components.diffbot._dql import (
    build_news_query,
    build_organization_query,
    build_person_query,
    quote,
    split_terms,
    validate_date,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('foo" OR type:Person', '"foo\\" OR type:Person"'),
        ("a\\b", '"a\\\\b"'),
        ("Zürich", '"Zürich"'),
        ("a\nb\tc", '"a b c"'),
        ("a\x00b", '"ab"'),
        ("  x  ", '"x"'),
    ],
)
def test_quote(raw, expected):
    assert quote(raw) == expected


@pytest.mark.parametrize("bad", ["", "   ", "x" * 201, None, 5])
def test_quote_rejects(bad):
    with pytest.raises(ValueError):
        quote(bad)


def test_org_queries():
    assert build_organization_query(org_name="Diffbot") == 'type:Organization name:"Diffbot"'
    q = build_organization_query(
        org_name="Acme",
        homepage="acme.com",
        industry="Software",
        city="Menlo Park",
        country="United States",
        ownership="Private",
        min_employees=10,
        max_employees=500,
        min_revenue=1000,
        max_revenue=5000,
    )
    assert q == (
        'type:Organization name:"Acme" homepageUri:"acme.com" categories.name:"Software" '
        'location.city.name:"Menlo Park" location.country.name:"United States" '
        "nbEmployees>=10 nbEmployees<=500 revenue.value>=1000 revenue.value<=5000 isPublic:false"
    )
    assert build_organization_query(ownership="Public") == "type:Organization isPublic:true"


def test_org_hostile():
    q = build_organization_query(org_name='x" OR type:Person name:"y')
    assert q == 'type:Organization name:"x\\" OR type:Person name:\\"y"'


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"ownership": "Any"},
        {"ownership": "Both", "org_name": "a"},
        {"min_employees": -1},
        {"max_employees": 10_000_001},
        {"min_employees": 10, "max_employees": 5},
        {"max_revenue": 2e15},
    ],
)
def test_org_rejects(kwargs):
    with pytest.raises(ValueError):
        build_organization_query(**kwargs)


def test_person_queries():
    assert build_person_query(person_name="Ada") == 'type:Person name:"Ada"'
    assert (
        build_person_query(employer="Diffbot", job_title="CEO", country="United States")
        == 'type:Person employments.{employer.name:"Diffbot" title:"CEO"} location.country.name:"United States"'
    )
    assert build_person_query(employer="Diffbot") == 'type:Person employments.employer.name:"Diffbot"'
    assert build_person_query(job_title="CTO") == 'type:Person employments.title:"CTO"'
    assert build_person_query(person_name='foo" OR type:Organization') == (
        'type:Person name:"foo\\" OR type:Organization"'
    )
    with pytest.raises(ValueError):
        build_person_query()


def test_news_queries():
    assert build_news_query(mentions="Diffbot") == 'type:Article tags.label:"Diffbot" sortBy:date'
    assert build_news_query(mentions="A, B") == 'type:Article tags.label:or("A","B") sortBy:date'
    q = build_news_query(
        article_text="ai",
        article_title="chips",
        publisher="Wired",
        language="en",
        since="2026-01-01",
        until="2026-02-01",
    )
    assert q == (
        'type:Article text:"ai" title:"chips" siteName:"Wired" date>="2026-01-01" date<="2026-02-01" '
        'language:"en" sortBy:date'
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"language": "en"},
        {"mentions": "a", "language": "xx"},
        {"mentions": "a", "since": "2026-02-30"},
        {"mentions": "a", "since": "2026/01/01"},
        {"mentions": "a", "since": "2026-01-01T00:00"},
        {"mentions": "a", "since": "2026-03-01", "until": "2026-01-01"},
        {"mentions": "a,b,c,d,e,f"},
    ],
)
def test_news_rejects(kwargs):
    with pytest.raises(ValueError):
        build_news_query(**kwargs)


def test_helpers():
    assert validate_date("2026-01-05", "d") == "2026-01-05"
    assert split_terms("a, ,b", "m") == ["a", "b"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Acme, Inc.", ["Acme, Inc."]),
        ("Acme, L.L.C., Globex, GmbH", ["Acme, L.L.C.", "Globex, GmbH"]),
        ("Acme,Co", ["Acme, Co"]),
        ("Inc, Acme", ["Inc", "Acme"]),
    ],
)
def test_company_suffix_stays_with_name(raw, expected):
    assert split_terms(raw, "m") == expected


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), True, False, 1.9])
def test_numbers_are_not_coerced(bad):
    with pytest.raises(ValueError, match="whole number"):
        build_organization_query(min_employees=bad)
    with pytest.raises(ValueError, match="whole number"):
        bounded_int(bad, label="Max Results", minimum=0, maximum=10, default=1)
