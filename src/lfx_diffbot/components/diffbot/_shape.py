"""Shape Knowledge Graph entities into compact Langflow Data rows."""

import json
import re
from typing import Any

from lfx.schema.data import Data

from lfx_diffbot.components.diffbot._client import clip

MAX_SUMMARY_CHARS = 500
# Limits for untrimmed records (raw DQL and Full Records).
MAX_STRING_CHARS = 4000
MAX_OUTPUT_CHARS = 100_000


def _drop_none(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def as_text(value: Any) -> str | None:
    """``value`` if it is a string; an unexpected type counts as missing."""
    return value if isinstance(value, str) else None


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _name(value: Any) -> str | None:
    return as_text(value.get("name") if isinstance(value, dict) else value)


def _summary(value: Any) -> str | None:
    return clip(value, MAX_SUMMARY_CHARS) if isinstance(value, str) else None


def _loc(entity: dict[str, Any]) -> dict[str, Any] | None:
    loc = entity.get("location")
    if not isinstance(loc, dict):
        return None
    return _drop_none(
        {
            "city": _name(loc.get("city")),
            "region": _name(loc.get("subregion")) or _name(loc.get("region")),
            "country": _name(loc.get("country")),
        }
    )


def trim_organization(e: dict[str, Any]) -> dict[str, Any]:
    revenue: dict[str, Any] = e["revenue"] if isinstance(e.get("revenue"), dict) else {}
    return _drop_none(
        {
            "name": as_text(e.get("name")),
            "homepageUri": as_text(e.get("homepageUri")),
            "summary": _summary(e.get("summary")),
            "nbEmployees": e.get("nbEmployees"),
            "revenue": _drop_none({"value": revenue.get("value"), "currency": revenue.get("currency")}),
            "isPublic": e.get("isPublic"),
            "location": _loc(e),
            "categories": [name for c in _list(e.get("categories"))[:5] if (name := _name(c))],
            "diffbotUri": e.get("diffbotUri"),
        }
    )


def _mentions(value: str | None, term: str) -> bool:
    """Case-insensitive whole-word match ("CTO" must not match "Director")."""
    term = " ".join(term.split())
    return bool(term and value and re.search(rf"(?<!\w){re.escape(term)}(?!\w)", value, re.IGNORECASE))


def trim_person(e: dict[str, Any], *, employer: str = "", job_title: str = "") -> dict[str, Any]:
    jobs = [
        _drop_none(
            {
                "title": as_text(emp.get("title")),
                "employer": _name(emp.get("employer")),
                "isCurrent": emp.get("isCurrent"),
            }
        )
        for emp in _list(e.get("employments"))
        if isinstance(emp, dict)
    ]
    # Stable sort: the role(s) the search matched come first, so the cut below keeps them.
    jobs.sort(key=lambda j: -(_mentions(j.get("employer"), employer) + _mentions(j.get("title"), job_title)))
    return _drop_none(
        {
            "name": as_text(e.get("name")),
            "summary": _summary(e.get("summary")),
            "employments": jobs[:3],
            "location": _loc(e),
            "linkedInUri": e.get("linkedInUri"),
            "diffbotUri": e.get("diffbotUri"),
        }
    )


def trim_article(e: dict[str, Any], *, include_text: bool = False) -> dict[str, Any]:
    date_v = e.get("date")
    if isinstance(date_v, dict):
        date_v = date_v.get("str")
    body = as_text(e.get("text"))
    summary = _summary(e.get("summary"))
    if not summary and not include_text:
        summary = _summary(body)  # Articles usually have no summary; give an excerpt instead.
    out = {
        "title": as_text(e.get("title")),
        # Knowledge Graph dates look like "d2026-12-01T10:00".
        "date": re.sub(r"^d(?=\d{4}-)", "", date_v) if isinstance(date_v, str) else None,
        "siteName": as_text(e.get("siteName")),
        "author": as_text(e.get("author")),
        "language": as_text(e.get("language")),
        "sentiment": e.get("sentiment"),
        "pageUrl": as_text(e.get("pageUrl")),
        "summary": summary,
    }
    if include_text and body is not None:
        out["text"] = clip(body, 4000)
    return _drop_none(out)


def render_text(kind: str, e: dict[str, Any]) -> str:
    """One-line-ish human-readable rendering stored under the Data ``text`` key (``e`` is a trimmed entity)."""
    loc = e.get("location") or {}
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


def entities(items: list[Any]) -> list[dict[str, Any]]:
    """The entity objects in a DQL ``data`` list; anything that is not an object is skipped."""
    found = (item.get("entity", item) if isinstance(item, dict) else None for item in items)
    return [entity for entity in found if isinstance(entity, dict)]


def _clip_strings(value: Any) -> Any:
    if isinstance(value, str):
        return clip(value, MAX_STRING_CHARS)
    if isinstance(value, dict):
        return {k: _clip_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clip_strings(v) for v in value]
    return value


def limit_records(records: list[dict[str, Any]]) -> list[Data]:
    """Clip long strings and stop adding whole rows past the total budget; at least one row is kept."""
    rows: list[Data] = []
    total = 0
    for record in records:
        clipped = _clip_strings(record)
        total += len(json.dumps(clipped, ensure_ascii=False, default=str))
        if rows and total > MAX_OUTPUT_CHARS:
            break
        rows.append(Data(data=clipped))
    return rows


def count_label(shown: int, total: int, noun: str = "results") -> str:
    return f"showing {shown} of {total} {noun} (size limit)" if shown < total else f"{shown} {noun}"


def entities_to_data(
    items: list[Any],
    kind: str,
    *,
    full_records: bool,
    include_text: bool = False,
    employer: str = "",
    job_title: str = "",
) -> tuple[list[Data], int]:
    """Return the rows for a DQL ``data`` list, and how many there were before any size limit."""
    records: list[dict[str, Any]] = []
    for entity in entities(items):
        if kind == "organization":
            shaped = trim_organization(entity)
        elif kind == "person":
            shaped = trim_person(entity, employer=employer, job_title=job_title)
        else:
            # A full record already carries the whole body, so it needs no excerpt.
            shaped = trim_article(entity, include_text=include_text or full_records)
        payload = dict(entity) if full_records else shaped
        summary = render_text(kind, shaped)
        # Articles may carry their body under "text"; keep it after the summary instead of overwriting it.
        body = as_text(payload.get("text")) or ""
        text = "\n\n".join(x for x in (summary, body) if x)
        records.append({**payload, "text": text or json.dumps(payload)[:500]})
    rows = limit_records(records) if full_records else [Data(data=r) for r in records]
    return rows, len(records)
