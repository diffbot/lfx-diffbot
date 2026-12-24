"""Injection-safe DQL builders (pure functions)."""

import re
from datetime import date, timedelta
from typing import Any

from lfx_diffbot.components.diffbot._client import whole_number

OWNERSHIP_OPTIONS = ["Any", "Public", "Private"]
LANGUAGES = ["Any", "en", "de", "fr", "es", "it", "pt", "nl", "ja", "zh", "ru", "ar", "ko"]
MAX_VALUE_LENGTH = 200
# The default Article index covers about 6 months; dates older than this need the archive.
ARCHIVE_AFTER_DAYS = 150
_COMPANY_SUFFIXES = {"inc", "llc", "ltd", "corp", "co", "gmbh"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def quote(value: Any, *, label: str = "value") -> str:
    """Return ``value`` as a safely escaped, double-quoted DQL string literal."""
    if not isinstance(value, str):
        msg = f"{label} must be text."
        raise ValueError(msg)  # noqa: TRY004
    cleaned = _CONTROL.sub("", " ".join(value.split()))
    if not cleaned:
        msg = f"{label} must not be empty."
        raise ValueError(msg)
    if len(cleaned) > MAX_VALUE_LENGTH:
        msg = f"{label} must be at most {MAX_VALUE_LENGTH} characters."
        raise ValueError(msg)
    return '"' + cleaned.replace("\\", "\\\\").replace('"', '\\"') + '"'


def clause(field: str, value: Any, *, label: str) -> str:
    return f"{field}:{quote(value, label=label)}"


def _set(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_date(value: str, label: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        msg = f"{label} must be a date in YYYY-MM-DD format."
        raise ValueError(msg)
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        msg = f"{label} is not a valid date (use YYYY-MM-DD)."
        raise ValueError(msg) from None


def validate_language(value: str) -> str:
    if value not in LANGUAGES:
        msg = f"Language must be one of: {', '.join(LANGUAGES)}."
        raise ValueError(msg)
    return value


def split_terms(value: str, label: str, limit: int = 5) -> list[str]:
    terms: list[str] = []
    for part in (t.strip() for t in value.split(",")):
        if not part:
            continue
        # "Acme, Inc." is one company name, not two terms.
        if terms and part.replace(".", "").lower() in _COMPANY_SUFFIXES:
            terms[-1] = f"{terms[-1]}, {part}"
        else:
            terms.append(part)
    if len(terms) > limit:
        msg = f"{label} accepts at most {limit} comma-separated terms."
        raise ValueError(msg)
    return terms


def today() -> date:
    return date.today()


def needs_archive(*dates: str) -> bool:
    """True when any of the (already validated) ``YYYY-MM-DD`` dates is older than the default index."""
    cutoff = today() - timedelta(days=ARCHIVE_AFTER_DAYS)
    return any(_set(d) and date.fromisoformat(d.strip()) < cutoff for d in dates)


def _number(value: Any, label: str, maximum: float) -> int | None:
    if not isinstance(value, bool) and value in (None, 0, ""):
        return None
    number = whole_number(value, label)
    if number < 0 or number > maximum:
        msg = f"{label} must be between 0 and {int(maximum)}."
        raise ValueError(msg)
    return number


def _range(field: str, low: int | None, high: int | None, label: str) -> list[str]:
    if low is not None and high is not None and low > high:
        msg = f"Minimum {label} must not exceed maximum {label}."
        raise ValueError(msg)
    out = []
    if low is not None:
        out.append(f"{field}>={low}")
    if high is not None:
        out.append(f"{field}<={high}")
    return out


def _location(city: str, country: str) -> list[str]:
    out = []
    if _set(city):
        out.append(clause("location.city.name", city, label="City"))
    if _set(country):
        out.append(clause("location.country.name", country, label="Country"))
    return out


def build_organization_query(
    *,
    org_name: str = "",
    homepage: str = "",
    industry: str = "",
    city: str = "",
    country: str = "",
    ownership: str = "Any",
    min_employees: int | None = None,
    max_employees: int | None = None,
    min_revenue: int | None = None,
    max_revenue: int | None = None,
) -> str:
    parts: list[str] = []
    if _set(org_name):
        parts.append(clause("name", org_name, label="Organization name"))
    if _set(homepage):
        parts.append(clause("homepageUri", homepage, label="Homepage"))
    if _set(industry):
        parts.append(clause("categories.name", industry, label="Industry"))
    parts.extend(_location(city, country))
    parts.extend(
        _range(
            "nbEmployees",
            _number(min_employees, "Minimum employees", 10_000_000),
            _number(max_employees, "Maximum employees", 10_000_000),
            "employees",
        )
    )
    parts.extend(
        _range(
            "revenue.value",
            _number(min_revenue, "Minimum revenue", 1e15),
            _number(max_revenue, "Maximum revenue", 1e15),
            "revenue",
        )
    )
    if ownership == "Public":
        parts.append("isPublic:true")
    elif ownership == "Private":
        parts.append("isPublic:false")
    elif ownership not in ("Any", "", None):
        msg = f"Ownership must be one of: {', '.join(OWNERSHIP_OPTIONS)}."
        raise ValueError(msg)
    if not parts:
        msg = (
            "Organization search needs at least one filter "
            "(name, homepage, industry, location, size, revenue, or ownership)."
        )
        raise ValueError(msg)
    return " ".join(["type:Organization", *parts])


def build_person_query(
    *, person_name: str = "", employer: str = "", job_title: str = "", city: str = "", country: str = ""
) -> str:
    parts: list[str] = []
    if _set(person_name):
        parts.append(clause("name", person_name, label="Person name"))
    if _set(employer) and _set(job_title):
        parts.append(
            "employments.{"
            + clause("employer.name", employer, label="Employer")
            + " "
            + clause("title", job_title, label="Job title")
            + "}"
        )
    elif _set(employer):
        parts.append(clause("employments.employer.name", employer, label="Employer"))
    elif _set(job_title):
        parts.append(clause("employments.title", job_title, label="Job title"))
    parts.extend(_location(city, country))
    if not parts:
        msg = "Person search needs at least one filter (name, employer, job title, or location)."
        raise ValueError(msg)
    return " ".join(["type:Person", *parts])


def build_news_query(
    *,
    mentions: str = "",
    article_text: str = "",
    article_title: str = "",
    publisher: str = "",
    language: str = "Any",
    since: str = "",
    until: str = "",
) -> str:
    parts: list[str] = []
    terms = split_terms(mentions, "Mentions") if _set(mentions) else []
    if len(terms) == 1:
        parts.append(clause("tags.label", terms[0], label="Mentions"))
    elif terms:
        parts.append("tags.label:or(" + ",".join(quote(t, label="Mentions") for t in terms) + ")")
    if _set(article_text):
        parts.append(clause("text", article_text, label="Article text"))
    if _set(article_title):
        parts.append(clause("title", article_title, label="Article title"))
    if _set(publisher):
        parts.append(clause("siteName", publisher, label="Publisher"))
    since_v = validate_date(since, "Since") if _set(since) else ""
    until_v = validate_date(until, "Until") if _set(until) else ""
    if since_v and until_v and since_v > until_v:
        msg = "Since must not be after Until."
        raise ValueError(msg)
    if since_v:
        parts.append(f'date>="{since_v}"')
    if until_v:
        parts.append(f'date<="{until_v}"')
    if not parts:
        msg = "News search needs at least one filter (mentions, text, title, publisher, or date range)."
        raise ValueError(msg)
    lang = validate_language(language or "Any")
    if lang != "Any":
        parts.append(f'language:"{lang}"')
    return " ".join(["type:Article", *parts, "sortBy:date"])
