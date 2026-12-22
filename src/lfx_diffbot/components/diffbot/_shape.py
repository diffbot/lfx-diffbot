"""Shape Knowledge Graph entities into compact Langflow Data rows."""

import json
from typing import Any

from lfx.schema.data import Data

from lfx_diffbot.components.diffbot._client import clip


def _drop_none(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def _loc(entity: dict[str, Any]) -> dict[str, Any] | None:
    loc = entity.get("location")
    if not isinstance(loc, dict):
        return None

    def pick(key: str) -> Any:
        value = loc.get(key)
        return value.get("name") if isinstance(value, dict) else value

    return _drop_none({"city": pick("city"), "region": pick("subregion") or pick("region"), "country": pick("country")})


def trim_organization(e: dict[str, Any]) -> dict[str, Any]:
    revenue: dict[str, Any] = e["revenue"] if isinstance(e.get("revenue"), dict) else {}
    return _drop_none(
        {
            "name": e.get("name"),
            "homepageUri": e.get("homepageUri"),
            "summary": clip(e["summary"], 500) if isinstance(e.get("summary"), str) else None,
            "nbEmployees": e.get("nbEmployees"),
            "revenue": _drop_none({"value": revenue.get("value"), "currency": revenue.get("currency")}),
            "isPublic": e.get("isPublic"),
            "location": _loc(e),
            "categories": [c.get("name") if isinstance(c, dict) else c for c in (e.get("categories") or [])[:5]],
            "diffbotUri": e.get("diffbotUri"),
        }
    )


def trim_person(e: dict[str, Any]) -> dict[str, Any]:
    jobs = []
    for emp in (e.get("employments") or [])[:3]:
        if not isinstance(emp, dict):
            continue
        employer = emp.get("employer")
        jobs.append(
            _drop_none(
                {
                    "title": emp.get("title"),
                    "employer": employer.get("name") if isinstance(employer, dict) else employer,
                    "isCurrent": emp.get("isCurrent"),
                }
            )
        )
    return _drop_none(
        {
            "name": e.get("name"),
            "summary": e.get("summary"),
            "employments": jobs,
            "location": _loc(e),
            "linkedInUri": e.get("linkedInUri"),
            "diffbotUri": e.get("diffbotUri"),
        }
    )


def trim_article(e: dict[str, Any], *, include_text: bool = False) -> dict[str, Any]:
    date_v = e.get("date")
    if isinstance(date_v, dict):
        date_v = date_v.get("str")
    out = {
        "title": e.get("title"),
        "date": date_v,
        "siteName": e.get("siteName"),
        "author": e.get("author"),
        "language": e.get("language"),
        "sentiment": e.get("sentiment"),
        "pageUrl": e.get("pageUrl"),
        "summary": e.get("summary"),
    }
    if include_text and isinstance(e.get("text"), str):
        out["text"] = clip(e["text"], 4000)
    return _drop_none(out)


def render_text(kind: str, e: dict[str, Any]) -> str:
    """One-line-ish human-readable rendering stored under the Data ``text`` key."""
    loc = _loc(e) or {}
    where = ", ".join(str(v) for v in (loc.get("city"), loc.get("country")) if v)
    if kind == "organization":
        head = " — ".join(x for x in (e.get("name"), where) if x)
        return "\n".join(x for x in (head, e.get("homepageUri"), (e.get("summary") or "")[:240]) if x)
    if kind == "person":
        jobs = e.get("employments") or []
        role = ""
        if jobs:
            role = " at ".join(str(x) for x in (jobs[0].get("title"), jobs[0].get("employer")) if x)
        head = " — ".join(x for x in (e.get("name"), role, where) if x)
        return "\n".join(x for x in (head, (e.get("summary") or "")[:240]) if x)
    head = " — ".join(str(x) for x in (e.get("title"), e.get("siteName"), e.get("date")) if x)
    return "\n".join(x for x in (head, e.get("pageUrl"), (e.get("summary") or "")[:240]) if x)


def entities_to_data(response: Any, kind: str, *, full_records: bool, include_text: bool = False) -> list[Data]:
    rows: list[Data] = []
    for item in response.get("data") or []:
        entity = item.get("entity", item) if isinstance(item, dict) else {}
        if full_records:
            payload = dict(entity)
        elif kind == "organization":
            payload = trim_organization(entity)
        elif kind == "person":
            payload = trim_person(entity)
        else:
            payload = trim_article(entity, include_text=include_text)
        summary = render_text(kind, payload if not full_records else _as_shaped(kind, entity))
        # Articles may carry their body under "text"; keep it after the summary instead of overwriting it.
        body = payload.get("text") if isinstance(payload.get("text"), str) else ""
        text = "\n\n".join(x for x in (summary, body) if x)
        rows.append(Data(data={**payload, "text": text or json.dumps(payload)[:500]}))
    return rows


def _as_shaped(kind: str, entity: dict[str, Any]) -> dict[str, Any]:
    if kind == "organization":
        return trim_organization(entity)
    if kind == "person":
        return trim_person(entity)
    return trim_article(entity)
