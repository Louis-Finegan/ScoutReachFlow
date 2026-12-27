"""Console interface. All email delivery is an explicit, separate command."""
from __future__ import annotations

import argparse
import copy
import csv
import json
import sys
from importlib.resources import files
from pathlib import Path

from . import __version__
from .privacy import private_directory, private_open, private_text
from .agents import create_provider
from .core import WorkflowError, digest, domain, email_address, load_config, stamp
from .locking import coordinator_lock
from .mail import (SMTPTransport, confirm_human_rejection, dispatch, ingest_message,
                   queue_followups, resolve_attempt, sync_imap)
from .pipeline import FixtureProvider, export_report, run_research
from .store import Store


def packaged_json(name):
    return json.loads(files("scoutreachflow").joinpath("data", name).read_text(encoding="utf-8"))


def emit(value):
    print(json.dumps(value, indent=2, ensure_ascii=False))


def demo(directory):
    directory = Path(directory)
    private_directory(directory)
    config = packaged_json("career.json")
    config_path = directory / "config.json"
    if config_path.exists():
        # A second run reuses identical config and persistent state.
        config = load_config(config_path)
    else:
        private_text(config_path, json.dumps(config, indent=2) + "\n")
    fixtures = packaged_json("demo.json")
    bundles = {}
    for host, fixture in fixtures["companies"].items():
        source = copy.deepcopy(fixture["source"])
        source["checked_at"], source["content_hash"] = stamp(), digest(source["text"])
        bundles[host] = {"sources": [source], "errors": []}
    with coordinator_lock(directory / "state.sqlite3"):
        store = Store(directory / "state.sqlite3", config)
        try:
            result = run_research(config, store, FixtureProvider(fixtures["companies"]),
                fixtures["candidates"], fetcher=lambda host: bundles[host])
            report_path = export_report(config, store, directory / "reports")
            emit({**result, "report": report_path,
                  "notice": "Fictional fixtures. No network, model API, inbox access or email delivery occurred."})
        finally:
            store.close()


def parser():
    p = argparse.ArgumentParser(prog="scoutreachflow", description="ScoutReachFlow: evidence-based research and personal outreach.")
    p.add_argument("--version", action="version", version=f"ScoutReachFlow {__version__}")
    p.add_argument("--config", default="campaign/config.json")
    p.add_argument("--state", help="Defaults to state.sqlite3 beside the config.")
    sub = p.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Create a private campaign directory.")
    init.add_argument("--directory", default="campaign")
    init.add_argument("--example", choices=("career", "partnership"), default="career")
    sample = sub.add_parser("demo", help="Run the complete research/draft path with fictional data, offline.")
    sample.add_argument("--directory", default="demo-run")
    for name in ("run", "cycle"):
        cmd = sub.add_parser(name, help="Research and draft" + ("; optionally sync and send." if name == "cycle" else "."))
        cmd.add_argument("--seeds", help="JSON array of {domain, name?}; otherwise use configured Brave discovery.")
        cmd.add_argument("--refresh", action="store_true", help="Refresh sources and regenerate unsent drafts; revokes approvals.")
        if name == "cycle":
            cmd.add_argument("--live", action="store_true", help="Also sync the inbox and dispatch allowed messages.")
    send = sub.add_parser("send", help="Preview delivery, or dispatch with --live.")
    send.add_argument("--live", action="store_true")
    approve = sub.add_parser("approve", help="Approve the exact content hash shown in the report.")
    approve.add_argument("id")
    approve.add_argument("--digest", required=True)
    edit = sub.add_parser("edit", help="Replace a draft body and revoke its approval.")
    edit.add_argument("id")
    edit.add_argument("--body-file", required=True)
    edit.add_argument("--subject")
    suppress = sub.add_parser("suppress", help="Block all future sends to an address or company domain.")
    suppress.add_argument("key")
    suppress.add_argument("--reason", required=True)
    history = sub.add_parser("history-import", help="Import prior contacts from a domain,email,status CSV.")
    history.add_argument("file")
    history_out = sub.add_parser("history-export", help="Export contact reservations and suppressions as a portable CSV.")
    history_out.add_argument("file")
    confirm = sub.add_parser("history-confirm", help="Record that you checked prior contacts and applications.")
    confirm.add_argument("--note", required=True)
    sub.add_parser("sync-inbox", help="Read the configured IMAP folder without marking messages read.")
    ingest = sub.add_parser("ingest-reply", help="Import a reply .eml instead of connecting IMAP.")
    ingest.add_argument("file")
    rejection = sub.add_parser("confirm-rejection", help="Confirm a reviewed human rejection and queue one brief thanks.")
    rejection.add_argument("event_id")
    sub.add_parser("followups", help="Queue at most one follow-up per original outreach.")
    resolve = sub.add_parser("resolve", help="Resolve an interrupted/uncertain delivery using provider evidence.")
    resolve.add_argument("id")
    resolve.add_argument("--delivered", choices=("yes", "no"), required=True)
    resolve.add_argument("--note", required=True)
    report = sub.add_parser("export", help="Write a private Markdown/JSON review report and .eml previews.")
    report.add_argument("--directory")
    cleanup = sub.add_parser("cache-cleanup", help="Preview expired cache rows; use --apply to delete only expired cache rows.")
    cleanup.add_argument("--apply", action="store_true")
    sub.add_parser("status", help="Show state counts and pending work.")
    return p


def live_send(store, config):
    if not config["delivery"]["enabled"]:
        raise WorkflowError("Set delivery.enabled=true before requesting live delivery.")
    if config["delivery"]["require_inbox_sync"]:
        result = sync_imap(store)
        if result["has_more"]:
            return {"sync": result, "sent": [], "reason": "Inbox backlog remains. Run sync-inbox again before sending."}
    transport = SMTPTransport()
    return {"sent": dispatch(store, config, transport)}


def execute(args, config, store):
    command = args.command
    if command in ("run", "cycle"):
        candidates = None
        if args.seeds:
            candidates = json.loads(Path(args.seeds).read_text(encoding="utf-8"))
            if not isinstance(candidates, list):
                raise WorkflowError("Seed input must be a JSON array.")
        result = run_research(config, store, create_provider(), candidates, args.refresh,
                              refresh_due=command == "cycle")
        if command == "cycle":
            result["followups"] = queue_followups(store, config)
            if args.live:
                result["delivery"] = live_send(store, config)
        result["report"] = export_report(config, store, Path(args.config).parent / "reports")
        return result
    if command == "send":
        if not args.live:
            return {"dry_run": True, "drafts": [dict(r) for r in store.db.execute(
                "SELECT id,recipient,kind,content_hash,approval_hash,auto_eligible,attachments FROM messages WHERE status='draft'")],
                "notice": "No network or sends. Use send --live only after reviewing the campaign."}
        return live_send(store, config)
    if command == "approve":
        store.approve(args.id, args.digest, config=config)
        return {"approved": args.id}
    if command == "edit":
        store.edit(args.id, Path(args.body_file).read_text(encoding="utf-8"), args.subject)
        return {"edited": args.id, "notice": "Export the new contents and approve the new digest."}
    if command == "suppress":
        key = email_address(args.key) if "@" in args.key else domain(args.key)
        with store.transaction():
            store.suppress(key, args.reason)
        return {"suppressed": key}
    if command == "history-import":
        with Path(args.file).open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        imported = []
        # Validate all rows before making any change.
        for row in rows:
            address = email_address(row["email"].strip()) if row.get("email", "").strip() else ""
            host = domain(row.get("domain", "").strip() or address.rsplit("@", 1)[-1])
            if row.get("status") not in ("contacted", "applied", "rejected", "opt_out", "bounce", "drafted", "reserved"):
                raise WorkflowError("History status must be contacted, applied, rejected, opt_out, bounce, drafted or reserved.")
            imported.append((host, address, row["status"]))
        with store.transaction():
            for host, address, status in imported:
                store.suppress(host, "imported:" + status)
                if address:
                    store.suppress(address, "imported:" + status)
        return {"imported": len(imported)}
    if command == "history-export":
        path = Path(args.file)
        with private_open(path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["domain", "email", "status"])
            writer.writeheader()
            for row in store.db.execute("SELECT domain,recipient,status FROM messages WHERE kind='initial'"):
                writer.writerow({"domain": row[0], "email": row[1], "status": "contacted" if row[2] == "sent" else "reserved"})
            for row in store.db.execute("SELECT key,reason FROM suppressions"):
                writer.writerow({"domain": row[0].rsplit("@", 1)[-1] if "@" in row[0] else row[0],
                    "email": row[0] if "@" in row[0] else "", "status": "opt_out" if "opt_out" in row[1] else "contacted"})
        return {"history_export": str(path)}
    if command == "history-confirm":
        if not args.note.strip():
            raise WorkflowError("Describe the history sources you checked, even if this is your first campaign.")
        with store.transaction():
            store.set_meta("history_confirmed_at", stamp())
            store.set_meta("history_coverage", args.note)
            store.audit("history_confirmed", {"coverage": args.note})
        return {"history_confirmed": True, "coverage": args.note}
    if command == "sync-inbox":
        return sync_imap(store)
    if command == "ingest-reply":
        return {"category": ingest_message(store, Path(args.file).read_bytes())}
    if command == "confirm-rejection":
        return {"draft_id": confirm_human_rejection(store, config, args.event_id)}
    if command == "followups":
        return {"draft_ids": queue_followups(store, config)}
    if command == "resolve":
        resolve_attempt(store, args.id, args.delivered == "yes", args.note)
        return {"resolved": args.id, "delivered": args.delivered == "yes"}
    if command == "export":
        return {"report": export_report(config, store, args.directory or Path(args.config).parent / "reports")}
    if command == "cache-cleanup":
        return store.cleanup_cache(args.apply)
    if command == "status":
        return {"messages": {row[0]: row[1] for row in store.db.execute("SELECT status,COUNT(*) FROM messages GROUP BY status")},
                "companies": {row[0]: row[1] for row in store.db.execute("SELECT decision,COUNT(*) FROM companies GROUP BY decision")},
                "inbox_categories": {row[0]: row[1] for row in store.db.execute("SELECT category,COUNT(*) FROM incoming GROUP BY category")},
                "history_confirmed": bool(store.meta("history_confirmed_at"))}
    raise WorkflowError("Unsupported command.")


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "init":
            directory = Path(args.directory)
            private_directory(directory)
            target = directory / "config.json"
            if target.exists():
                raise WorkflowError("A configuration already exists there; choose a different directory.")
            private_text(target, json.dumps(packaged_json(args.example + ".json"), indent=2) + "\n")
            private_directory(directory / "attachments")
            private_text(directory / ".gitignore", "*\n!.gitignore\n")
            emit({"config": str(target), "next": "Edit the fictional profile, criteria and queries before live research."})
            return 0
        if args.command == "demo":
            demo(args.directory)
            return 0
        config = load_config(args.config)
        state = Path(args.state) if args.state else Path(args.config).parent / "state.sqlite3"
        with coordinator_lock(state):
            store = Store(state, config)
            try:
                emit(execute(args, config, store))
            finally:
                store.close()
        return 0
    except (WorkflowError, OSError, ValueError, KeyError, TypeError) as exc:
        # Never echo third-party exception contents, which may contain secrets or private text.
        message = str(exc) if isinstance(exc, WorkflowError) else f"Input or local operation failed ({type(exc).__name__})."
        print("Error: " + message, file=sys.stderr)
        return 2
