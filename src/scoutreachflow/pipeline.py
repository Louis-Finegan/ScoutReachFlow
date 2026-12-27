"""One coordinator, independent research contexts, and a deterministic writer."""
from __future__ import annotations

import copy
import html
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from pathlib import Path

from .privacy import private_directory, private_text, private_bytes
from .agents import AgentRunner, BudgetExceeded, reconcile, render_initial, validate_assessment
from .attachments import attachment_manifest, load_attachments
from .core import published_addresses, WorkflowError, digest, domain, now, parse_time, profile_hash, stamp
from .mail import build_message
from .web import FETCH_POLICY_VERSION, CompanyFetcher, create_discovery


def discover(config, store, search=None):
    search = search or create_discovery(config)
    candidates = []
    for query in config["target"]["queries"][:config["research"]["max_queries_per_run"]]:
        identity = getattr(search, "identity", type(search).__module__ + "." + type(search).__qualname__)
        key = "discovery:" + digest([identity, query])
        results = store.cached(key)
        if results is None:
            if hasattr(search, "result_limit"):
                results = search.search(query, count=search.result_limit)
            else:
                results = search.search(query)
            store.cache(key, results, 6)
        for result in results:
            try:
                host = domain(result["url"])
            except (WorkflowError, ValueError):
                continue
            candidate = {"domain": host, "name": result.get("company_name", host)}
            if result.get("discovery"):
                candidate["discovery"] = result["discovery"]
            candidates.append(candidate)
    return candidates


def eligible_candidates(config, store, candidates, refresh=False, refresh_domains=None):
    selected, skipped, seen = [], [], set()
    t, r = config["target"], config["research"]
    for candidate in candidates:
        try:
            host = domain(candidate["domain"])
        except (WorkflowError, KeyError, ValueError):
            skipped.append({"domain": "invalid", "reason": "Invalid candidate domain."})
            continue
        reason = None
        refresh_this = refresh or host in (refresh_domains or set())
        if host in seen:
            reason = "Duplicate domain in discovery."
        seen.add(host)
        blocked = t["exclude_domains"] + t["discovery_skip_domains"]
        if any(host == item or host.endswith("." + item) for item in blocked):
            reason = "Excluded or directory domain."
        if store.suppression(host):
            reason = "Suppressed company."
        if not refresh_this and store.has_initial(host):
            reason = "Already drafted or contacted."
        prior = store.company(host)
        if not refresh_this and prior and prior["decision"] != "deferred" and now() - parse_time(prior["checked_at"]) < timedelta(days=r["recheck_days"]):
            reason = "Within the research cooldown."
        if reason:
            skipped.append({"domain": host, "reason": reason})
        elif len(selected) < r["max_companies_per_run"]:
            item = {"domain": host, "name": candidate.get("name", host)}
            if candidate.get("discovery"):
                item["discovery"] = candidate["discovery"]
            selected.append(item)
    return selected, skipped


def run_research(config, store, provider, candidates=None, refresh=False, fetcher=None, search=None, refresh_due=False):
    r = config["research"]
    # Validate selected local documents before any billable research or discovery.
    attachments = attachment_manifest(load_attachments(config))
    if candidates is None:
        if refresh:
            candidates = [{"domain": row[0]} for row in store.db.execute("SELECT domain FROM companies ORDER BY checked_at")]
        else:
            candidates = discover(config, store, search)
    due = set()
    if refresh_due:
        cutoff = now() - timedelta(days=config["delivery"]["followup_after_days"])
        for row in store.db.execute("SELECT * FROM messages WHERE kind='initial' AND status='sent'"):
            if row["sent_at"] and parse_time(row["sent_at"]) <= cutoff and not store.suppression(row["domain"], row["recipient"]):
                replied = store.db.execute("SELECT 1 FROM incoming WHERE domain=?", (row["domain"],)).fetchone()
                attempted = store.db.execute("SELECT 1 FROM messages WHERE domain=? AND kind='followup' AND status!='draft'", (row["domain"],)).fetchone()
                if not replied and not attempted:
                    due.add(row["domain"])
        candidates = [{"domain": host} for host in sorted(due)] + candidates
    selected, skipped = eligible_candidates(config, store, candidates, refresh, due)
    runner = AgentRunner(config, store, provider)
    fetched, pending = {}, {}
    fetcher = fetcher or (lambda host: CompanyFetcher(host).collect(r["max_pages_per_company"], r["max_page_chars"]))
    # Only network retrieval runs in parallel. SQLite and agent calls have one owner.
    with ThreadPoolExecutor(max_workers=r["io_workers"]) as pool:
        for candidate in selected:
            host = candidate["domain"]
            key = "pages:" + digest([FETCH_POLICY_VERSION, host, r["max_pages_per_company"], r["max_page_chars"]])
            cached = None if refresh else store.cached(key)
            if cached is not None:
                fetched[host] = cached
            else:
                pending[pool.submit(fetcher, host)] = (host, key)
        for future in as_completed(pending):
            host, key = pending[future]
            try:
                bundle = future.result()
            except Exception as exc:
                bundle = {"sources": [], "errors": [f"Retrieval failed ({type(exc).__name__})."]}
            fetched[host] = bundle
            if bundle["sources"]:
                store.cache(key, bundle, r["page_cache_hours"])
    outcomes = []
    for candidate in selected:
        host = candidate["domain"]
        bundle = fetched[host]
        record = {"sources": bundle["sources"], "retrieval_errors": bundle.get("errors", []),
                  "profile_hash": profile_hash(config), "research": None, "review": None,
                  "review_method": "not_run", "retrieval_policy": FETCH_POLICY_VERSION}
        if candidate.get("discovery"):
            record["discovery"] = candidate["discovery"]
        decision, reason = "hold", "No first-party source was retrieved."
        try:
            if record["sources"]:
                addresses = {address for source in record["sources"]
                             for address in published_addresses(source["text"])
                             if domain(address.rsplit("@", 1)[1]) == host}
                if not addresses:
                    raise WorkflowError("No published company-domain address found; no model call was needed.")
                research = validate_assessment(runner.assess(host, record["sources"]), host,
                    record["sources"], config["target"]["criteria"], r["max_source_age_hours"])
                record["research"] = research
                decision, reason = reconcile(research)
                if decision == "ready" and r["review_mode"] == "independent":
                    review = validate_assessment(runner.assess(host, record["sources"], "reviewer"), host,
                        record["sources"], config["target"]["criteria"], r["max_source_age_hours"])
                    record["review"] = review
                    record["review_method"] = "independent_stateless_source_review"
                    decision, reason = reconcile(research, review)
                elif decision == "ready":
                    record["review_method"] = "manual_approval_required"
        except BudgetExceeded as exc:
            decision, reason = "deferred", str(exc)
            record["error_type"] = type(exc).__name__
        except WorkflowError as exc:
            decision, reason = "hold", str(exc)
            record["error_type"] = type(exc).__name__
        if decision == "ready" and (store.suppression(host, record["research"]["contact"]["email"]) or
                                    store.has_initial_recipient(record["research"]["contact"]["email"], host)):
            decision, reason = "hold", "Recipient already reserved or suppressed."
        record["reason"] = reason
        name = record["research"]["company_name"] if record["research"] else candidate["name"]
        with store.transaction():
            store.record_company(host, name, decision, record)
            if decision == "ready":
                subject, body = render_initial(config, record["research"])
                auto_eligible = record["review_method"] == "independent_stateless_source_review"
                identifier = store.draft(config, host, record["research"]["contact"]["email"],
                    "initial", subject, body, auto_eligible, evidence_hash=digest(record), replace=refresh or host in due,
                    attachments=attachments)
                record_id = identifier
            else:
                record_id = None
                # A refreshed blocker revokes previous unsent approvals.
                store.db.execute("UPDATE messages SET approval_hash=NULL,auto_eligible=0 WHERE domain=? AND status='draft'", (host,))
            store.audit("company_assessed", {"domain": host, "decision": decision, "reason": reason})
        outcomes.append({"domain": host, "decision": decision, "reason": reason, "draft_id": record_id})
    report = {"as_of": stamp(), "profile_hash": profile_hash(config), "outcomes": outcomes,
              "skipped": skipped, "metrics": runner.stats,
              "provider": provider.identity,
              "mode": "offline_fixture" if getattr(provider, "is_fixture", False) else "live"}
    store.audit("research_run", report)
    return report


def export_report(config, store, directory):
    directory = Path(directory)
    private_directory(directory)
    messages = [dict(row) for row in store.db.execute("SELECT * FROM messages ORDER BY created_at,id")]
    companies = [dict(row) for row in store.db.execute("SELECT * FROM companies ORDER BY domain")]
    incoming = [dict(row) for row in store.db.execute("SELECT * FROM incoming ORDER BY received_at")]
    attempts = [dict(row) for row in store.db.execute("SELECT * FROM attempts ORDER BY id")]
    audit = [dict(row) for row in store.db.execute("SELECT * FROM audit ORDER BY id")]
    data = {"exported_at": stamp(), "companies": companies, "messages": messages,
            "incoming": incoming, "attempts": attempts, "audit": audit}
    private_text(directory / "report.json", json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    def safe(value):
        return html.escape(str(value)).replace("|", "\\|").replace("\n", " ")
    lines = ["# Outreach review", "", "Generated " + stamp(), "",
        "These are private campaign outputs. Source checks are not a guarantee of eligibility or deliverability.", "",
        "| Company | Decision | Reason |", "|---|---|---|"]
    for company in companies:
        record = json.loads(company["record"])
        lines.append(f"| {safe(company['name'])} | {safe(company['decision'])} | {safe(record.get('reason', ''))} |")
    for row in messages:
        lines += ["", "## Draft " + row["id"], "", f"To: {safe(row['recipient'])}  ",
                  f"Status: {row['status']} / {row['kind']}  ", f"Subject: {safe(row['subject'])}", "",
                  "```text", row["body"].replace("```", "'''"), "```", "",
                  "Approval digest: `" + row["content_hash"] + "`"]
        manifest = json.loads(row["attachments"])
        lines += ["", "Attachments: " + (", ".join(safe(item["filename"]) for item in manifest) or "none")]
        if manifest:
            lines.append("")
        for item in manifest:
            lines.append(f"- {safe(item['filename'])}: {item['size_bytes']} bytes; SHA-256 `{item['sha256']}`")
        preview = directory / (row["id"] + ".eml")
        try:
            private_bytes(preview, build_message(config, row).as_bytes())
        except WorkflowError as exc:
            # Do not touch unexpected links or unrelated filesystem objects.
            if not preview.is_symlink() and preview.is_file() and preview.stat().st_nlink == 1:
                preview.unlink()
            lines += ["", "Email preview unavailable: " + safe(str(exc))]
    lines += ["", "## Inbox review queue", "", "| Event | Category | Sender | Subject |", "|---|---|---|---|"]
    lines.extend(f"| {safe(e['id'])} | {safe(e['category'])} | {safe(e['sender'])} | {safe(e['subject'])} |" for e in incoming)
    private_text(directory / "report.md", "\n".join(lines) + "\n")
    return str(directory / "report.md")


class FixtureProvider:
    """Explicit recorded fixtures for demos/tests; never represented as live research."""
    identity = "fixture-v1"
    is_fixture = True

    def __init__(self, packets):
        self.packets = packets

    def complete(self, system, packet, schema, output_limit):
        result = self.packets[packet["company_domain"]]
        role = "review" if system.startswith("Independently") else "research"
        return copy.deepcopy(result.get(role, result["research"])), {
            "input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0}
