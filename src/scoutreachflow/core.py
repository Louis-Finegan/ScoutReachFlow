"""Configuration, identity and time. No personal rules live in the engine."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


class WorkflowError(Exception):
    """An actionable failure that can be shown without leaking credentials."""


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(value: datetime | None = None) -> str:
    return (value or now()).astimezone(timezone.utc).isoformat()


def parse_time(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise WorkflowError("Timestamps must include a UTC offset.")
    return result.astimezone(timezone.utc)


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def profile_hash(config):
    # Operational limits and the delivery enable switch can change without rewriting history.
    return digest({k: config[k] for k in ("profile", "target", "message")} | {
        "review_mode": config["research"]["review_mode"]})


def domain(value: str) -> str:
    value = value.strip().lower().rstrip(".")
    if "://" in value:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (443, None):
            raise WorkflowError("Company URLs must use HTTPS without credentials or custom ports.")
        value = parsed.hostname or ""
    value = value.removeprefix("www.").encode("idna").decode("ascii")
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", value):
        raise WorkflowError("Invalid company domain.")
    return value


def email_address(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+", value):
        raise WorkflowError("Expected a single email address without a display name.")
    local, host = value.rsplit("@", 1)
    if len(value) > 254 or local.startswith(".") or local.endswith(".") or ".." in local:
        raise WorkflowError("Invalid email address.")
    domain(host)  # Validate, preserving www if it is literally part of the email domain.
    return local.lower() + "@" + host.lower().rstrip(".").encode("idna").decode("ascii")


def one_line(value: str, label: str, limit: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise WorkflowError(f"Invalid {label}; use a short single line.")
    return value.strip()


def positive_int(value, label, maximum=1000000, minimum=1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise WorkflowError(f"{label} must be an integer from {minimum} to {maximum}.")


def load_config(path: str | Path) -> dict:
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        validate_config(config)
        config["_config_directory"] = str(Path(path).resolve().parent)
        return config
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise WorkflowError("Invalid configuration. Compare it with examples/career.json.") from exc


def validate_config(c: dict):
    if c.get("schema_version") != 1:
        raise WorkflowError("Only configuration schema_version 1 is supported.")
    for key in ("profile", "target", "message", "research", "delivery"):
        if not isinstance(c.get(key), dict):
            raise WorkflowError(f"Missing configuration object: {key}")
    p, t, m, r, d = (c[k] for k in ("profile", "target", "message", "research", "delivery"))
    for key in ("name", "background", "offer", "goal"):
        one_line(p[key], f"profile.{key}", 1500)
    email_address(p["email"])
    for key in ("availability", "authorization_statement"):
        if not isinstance(p.get(key, ""), str) or "\n" in p.get(key, ""):
            raise WorkflowError(f"profile.{key} must be a single line or empty.")
    if not isinstance(p["signature"], str) or len(p["signature"]) > 2000:
        raise WorkflowError("Use a plain text signature under 2000 characters.")
    if not isinstance(t["queries"], list) or not t["queries"] or not all(isinstance(q, str) and 0 < len(q) <= 600 for q in t["queries"]):
        raise WorkflowError("target.queries must contain search queries up to 600 characters.")
    if not isinstance(t["criteria"], list) or len(t["queries"]) > 10 or len(t["criteria"]) > 12:
        raise WorkflowError("Use at most 10 queries and 12 screening criteria.")
    ids = []
    for criterion in t["criteria"]:
        one_line(criterion["id"], "criterion id", 40)
        one_line(criterion["description"], "criterion description", 500)
        ids.append(criterion["id"])
    if len(set(ids)) != len(ids):
        raise WorkflowError("Criterion IDs must be unique.")
    if not ids:
        raise WorkflowError("Specify at least one screening criterion.")
    for key in ("exclude_domains", "discovery_skip_domains"):
        t[key] = [domain(item) for item in t.get(key, [])]
    if "discovery" in c:
        discovery = c["discovery"]
        if not isinstance(discovery, dict) or discovery.get("provider") not in ("yc", "brave"):
            raise WorkflowError("discovery.provider must be yc or brave.")
        allowed = {"provider", "max_pages_per_query", "status", "locations", "max_team_size", "hiring_only"}
        if set(discovery) - allowed:
            raise WorkflowError("Unknown discovery setting; compare docs/configuration.md.")
        positive_int(discovery.get("max_pages_per_query", 2), "discovery.max_pages_per_query", 10)
        if discovery.get("status", "Active") not in ("Active", "Inactive", "Acquired", "Public"):
            raise WorkflowError("Use a YC status: Active, Inactive, Acquired or Public.")
        locations = discovery.get("locations", [])
        if not isinstance(locations, list) or len(locations) > 20:
            raise WorkflowError("discovery.locations must be a list of at most 20 location terms.")
        for location in locations:
            one_line(location, "discovery location", 100)
        if discovery.get("max_team_size") is not None:
            positive_int(discovery["max_team_size"], "discovery.max_team_size")
        if type(discovery.get("hiring_only", False)) is not bool:
            raise WorkflowError("discovery.hiring_only must be true or false.")
    one_line(m["subject"], "subject template", 150)
    if set(re.findall(r"\{([^{}]+)\}", m["subject"])) - {"company", "goal"}:
        raise WorkflowError("Subject templates support only {company} and {goal}.")
    one_line(m["ask"], "message.ask", 500)
    one_line(m["opt_out"], "message.opt_out", 300)
    if r["review_mode"] not in ("independent", "manual"):
        raise WorkflowError("research.review_mode must be independent or manual.")
    limits = {
        "max_companies_per_run": 100, "max_queries_per_run": 10,
        "max_pages_per_company": 6, "max_page_chars": 12000,
        "max_model_calls": 300, "max_run_tokens": 10000000,
        "max_output_tokens": 16000, "io_workers": 8,
        "page_cache_hours": 168, "model_cache_hours": 720,
        "max_source_age_hours": 168, "recheck_days": 90,
    }
    for key, maximum in limits.items():
        positive_int(r[key], f"research.{key}", maximum)
    if d["mode"] not in ("manual", "bounded_auto"):
        raise WorkflowError("delivery.mode must be manual or bounded_auto.")
    from .attachments import validate_filenames
    validate_filenames(d.get("attachments", []))
    if d["mode"] == "bounded_auto" and r["review_mode"] != "independent":
        raise WorkflowError("Automatic sending requires independent source review.")
    for key in ("enabled", "require_inbox_sync", "auto_ack_human_rejections"):
        if type(d[key]) is not bool:
            raise WorkflowError(f"delivery.{key} must be true or false.")
    ZoneInfo(d["timezone"])
    positive_int(d["daily_send_limit"], "delivery.daily_send_limit", 100)
    positive_int(d["daily_new_company_limit"], "delivery.daily_new_company_limit", 50)
    positive_int(d["followup_after_days"], "delivery.followup_after_days", 90)
    positive_int(d["inbox_max_age_minutes"], "delivery.inbox_max_age_minutes", 60)
    if not d["weekdays"] or any(type(day) is not int or day not in range(7) for day in d["weekdays"]):
        raise WorkflowError("Use weekday numbers 0 (Monday) to 6 (Sunday).")
    start, end = d["send_hours"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= 24:
        raise WorkflowError("Use send_hours [start, end] within one local day.")
    if d.get("ack_effective_after"):
        parse_time(d["ack_effective_after"])


def in_send_window(c: dict, when: datetime) -> bool:
    d = c["delivery"]
    local = when.astimezone(ZoneInfo(d["timezone"]))
    start, end = d["send_hours"]
    return local.weekday() in d["weekdays"] and start <= local.hour < end


def local_day(c: dict, when: datetime) -> str:
    return when.astimezone(ZoneInfo(c["delivery"]["timezone"])).date().isoformat()
