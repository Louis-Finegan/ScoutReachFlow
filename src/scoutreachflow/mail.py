"""Mail adapters and the dispatch journal. No mailbox action occurs on import."""
from __future__ import annotations

import email
import imaplib
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, parseaddr, parsedate_to_datetime

from .attachments import check_attachments, prepare_attachments
from .core import (WorkflowError, digest, domain, email_address, in_send_window,
                   local_day, now, parse_time, stamp)
from .web import FETCH_POLICY_VERSION


def build_message(config, row, attachments=None):
    attachments = prepare_attachments(config, row) if attachments is None else attachments
    check_attachments(config, row, attachments)
    message = EmailMessage(policy=policy.SMTP)
    message["From"] = formataddr((config["profile"]["name"], config["profile"]["email"]))
    message["To"] = row["recipient"]
    message["Subject"] = row["subject"]
    message["Message-ID"] = row["message_id"]
    message["Date"] = format_datetime(now())
    if row["in_reply_to"]:
        message["In-Reply-To"] = row["in_reply_to"]
        message["References"] = row["in_reply_to"]
    message.set_content(row["body"])
    for item in attachments:
        maintype, subtype = item["content_type"].split("/", 1)
        message.add_attachment(item["data"], maintype=maintype, subtype=subtype, filename=item["filename"])
    return message


def env_required(name):
    value = os.environ.get(name, "")
    if not value:
        raise WorkflowError(f"Set {name} before using this adapter.")
    return value


class SMTPTransport:
    def __init__(self):
        self.host = env_required("SMTP_HOST")
        self.user = env_required("SMTP_USERNAME")
        self.password = env_required("SMTP_PASSWORD")
        self.mode = os.environ.get("SMTP_SECURITY", "starttls")
        if self.mode not in ("starttls", "tls"):
            raise WorkflowError("SMTP_SECURITY must be starttls or tls. Plain SMTP is unsupported.")
        self.port = int(os.environ.get("SMTP_PORT", "465" if self.mode == "tls" else "587"))

    def send(self, message):
        # A demo cannot accidentally deliver to a reserved example address.
        for header in ("From", "To"):
            address = email_address(parseaddr(message[header])[1])
            host = address.rsplit("@", 1)[1]
            if (any(host == base or host.endswith("." + base) for base in ("example.com", "example.net", "example.org"))
                    or host.endswith((".example", ".test", ".invalid"))):
                raise WorkflowError("Replace all example email addresses before live delivery.")
        context = ssl.create_default_context()
        if self.mode == "tls":
            client = smtplib.SMTP_SSL(self.host, self.port, timeout=30, context=context)
        else:
            client = smtplib.SMTP(self.host, self.port, timeout=30)
        with client:
            if self.mode == "starttls":
                client.ehlo()
                client.starttls(context=context)
                client.ehlo()
            client.login(self.user, self.password)
            refused = client.send_message(message)
            if refused:
                raise WorkflowError("SMTP did not accept the recipient.")
        # SMTP acceptance is not an inbox-delivery receipt.
        return "smtp_accepted:" + message["Message-ID"]


def hold_attachment_error(store, identifier, reason):
    store.db.execute("UPDATE messages SET approval_hash=NULL,auto_eligible=0 WHERE id=? AND status='draft'", (identifier,))
    store.audit("attachments_held", {"id": identifier, "reason": reason})


def reserve_send(store, config, identifier, when=None, attachments=None):
    when = when or now()
    d = config["delivery"]
    with store.transaction():
        row = store.message(identifier)
        if row["status"] != "draft":
            return None, "Already attempted, sent or cancelled."
        approved = row["approval_hash"] == row["content_hash"]
        auto = d["mode"] == "bounded_auto" and bool(row["auto_eligible"])
        if not (approved or auto):
            return None, "Awaiting approval of this exact draft."
        if not d["enabled"]:
            return None, "Delivery is disabled in configuration."
        if not store.meta("history_confirmed_at"):
            return None, "Import prior outreach and confirm history coverage first."
        if not in_send_window(config, when):
            return None, "Outside the configured local sending window."
        if row["kind"] == "initial" and store.has_initial_recipient(row["recipient"], row["domain"]):
            return None, "Recipient already reserved by another company."
        if store.suppression(row["domain"], row["recipient"]):
            return None, "Recipient or company is suppressed."
        if d["require_inbox_sync"]:
            synced = store.meta("inbox_synced_at")
            age = (when - parse_time(synced)).total_seconds() if synced else float("inf")
            if not 0 <= age <= d["inbox_max_age_minutes"] * 60:
                return None, "Inbox sync is missing, incomplete or stale."
        inbound = store.db.execute("SELECT 1 FROM incoming WHERE domain=? LIMIT 1", (row["domain"],)).fetchone()
        if inbound and row["kind"] != "acknowledgement":
            return None, "A response arrived; outreach and follow-ups stop."
        if row["kind"] == "acknowledgement":
            event = store.db.execute("SELECT * FROM incoming WHERE id=?", (row["parent_id"],)).fetchone()
            if not event or event["category"] != "human_rejection" or not event["human_confirmed"]:
                return None, "A human rejection has not been confirmed."
            if store.db.execute("SELECT 1 FROM incoming WHERE domain=? AND category='opt_out'", (row["domain"],)).fetchone():
                return None, "An opt-out takes precedence over acknowledgements."
        else:
            company = store.company(row["domain"])
            if not company or company["decision"] != "ready":
                return None, "Company evidence is on hold."
            import json
            record = json.loads(company["record"])
            if record.get("retrieval_policy") != FETCH_POLICY_VERSION:
                return None, "Retrieval policy changed; refresh company evidence and review the draft."
            if row["evidence_hash"] != digest(record):
                return None, "Research changed; regenerate and review the draft."
            max_age = config["research"]["max_source_age_hours"]
            if any(not 0 <= (when - parse_time(s["checked_at"])).total_seconds() <= max_age * 3600 for s in record["sources"]):
                return None, "Source evidence expired; run research with --refresh."
            if row["kind"] == "followup":
                parent = store.message(row["parent_id"])
                if parent["status"] != "sent" or not parent["sent_at"]:
                    return None, "The original message is not confirmed sent."
                if when - parse_time(parent["sent_at"]) < timedelta(days=d["followup_after_days"]):
                    return None, "The follow-up interval has not elapsed."
        day = local_day(config, when)
        used = store.db.execute("SELECT COUNT(*) FROM attempts WHERE local_day=? AND status IN ('sending','sent','uncertain')", (day,)).fetchone()[0]
        new = store.db.execute("SELECT COUNT(*) FROM attempts WHERE local_day=? AND kind='initial' AND status IN ('sending','sent','uncertain')", (day,)).fetchone()[0]
        if used >= d["daily_send_limit"] or (row["kind"] == "initial" and new >= d["daily_new_company_limit"]):
            return None, "Daily sending allowance reached."
        try:
            attachments = prepare_attachments(config, row) if attachments is None else attachments
            check_attachments(config, row, attachments)
        except WorkflowError as exc:
            hold_attachment_error(store, identifier, str(exc))
            return None, str(exc)
        cursor = store.db.execute("INSERT INTO attempts(message_id,kind,local_day,status,attempted_at) VALUES (?,?,?,?,?)", (
            row["id"], row["kind"], day, "sending", stamp(when)))
        store.db.execute("UPDATE messages SET status='sending' WHERE id=?", (identifier,))
        store.audit("send_reserved", {"id": identifier, "attempt": cursor.lastrowid, "day": day})
        return cursor.lastrowid, "Reserved."


def dispatch(store, config, transport, when=None):
    results = []
    identifiers = [r[0] for r in store.db.execute("SELECT id FROM messages WHERE status='draft' ORDER BY created_at,id")]
    for identifier in identifiers:
        row = store.message(identifier)
        try:
            attachments = prepare_attachments(config, row)
        except WorkflowError as exc:
            with store.transaction():
                hold_attachment_error(store, identifier, str(exc))
            results.append({"id": identifier, "status": "held", "reason": str(exc)})
            continue
        attempt, reason = reserve_send(store, config, identifier, when, attachments=attachments)
        if attempt is None:
            results.append({"id": identifier, "status": "held", "reason": reason})
            continue
        row = store.message(identifier)
        try:
            receipt = transport.send(build_message(config, row, attachments=attachments))
        except Exception as exc:
            # The server may have accepted DATA before a timeout. Never automatically resend.
            with store.transaction():
                store.db.execute("UPDATE messages SET status='uncertain' WHERE id=?", (identifier,))
                store.db.execute("UPDATE attempts SET status='uncertain' WHERE id=?", (attempt,))
                store.audit("delivery_uncertain", {"id": identifier, "error_type": type(exc).__name__})
            results.append({"id": identifier, "status": "uncertain", "reason": "Check the provider before resolving this attempt."})
            continue
        with store.transaction():
            store.db.execute("UPDATE messages SET status='sent',sent_at=?,provider_receipt=? WHERE id=?", (
                stamp(when), str(receipt), identifier))
            store.db.execute("UPDATE attempts SET status='sent' WHERE id=?", (attempt,))
            store.audit("smtp_accepted", {"id": identifier, "receipt": str(receipt)})
        results.append({"id": identifier, "status": "sent", "reason": "Provider accepted the message."})
    return results


def resolve_attempt(store, identifier, delivered, note):
    if not note.strip():
        raise WorkflowError("Record evidence from the provider when resolving an attempt.")
    with store.transaction():
        row = store.message(identifier)
        if row["status"] not in ("sending", "uncertain"):
            raise WorkflowError("Only an uncertain or interrupted send needs reconciliation.")
        status = "sent" if delivered else "draft"
        store.db.execute("UPDATE messages SET status=?,sent_at=?,approval_hash=NULL,auto_eligible=0 WHERE id=?", (
            status, stamp() if delivered else None, identifier))
        store.db.execute("UPDATE attempts SET status=? WHERE message_id=? AND status IN ('sending','uncertain')", (
            "sent" if delivered else "confirmed_not_sent", identifier))
        store.audit("delivery_resolved", {"id": identifier, "delivered": delivered, "evidence": note})


def queue_followups(store, config, when=None):
    when = when or now()
    cutoff = when - timedelta(days=config["delivery"]["followup_after_days"])
    identifiers = []
    for row in store.db.execute("SELECT * FROM messages WHERE kind='initial' AND status='sent'").fetchall():
        if not row["sent_at"] or parse_time(row["sent_at"]) > cutoff:
            continue
        if store.suppression(row["domain"], row["recipient"]) or store.db.execute("SELECT 1 FROM incoming WHERE domain=?", (row["domain"],)).fetchone():
            continue
        company = store.company(row["domain"])
        if not company or company["decision"] != "ready":
            continue
        import json
        record = json.loads(company["record"])
        if record["research"]["contact"]["email"] != row["recipient"]:
            continue
        body = ("Hello,\n\nI'm following up on my message below. " + config["message"]["ask"] +
                "\n\n" + config["profile"]["signature"] + "\n\n" + config["message"]["opt_out"])
        identifier = store.draft(config, row["domain"], row["recipient"], "followup",
            "Re: " + row["subject"], body, bool(row["auto_eligible"]), parent_id=row["id"],
            in_reply_to=row["message_id"], evidence_hash=digest(record), replace=True)
        identifiers.append(identifier)
    return list(dict.fromkeys(identifiers))


def plain_body(message):
    if message.is_multipart():
        part = message.get_body(preferencelist=("plain",))
        if part is None:
            return "[No plain text body; inspect this message in your mail client.]"
    else:
        part = message
    try:
        return str(part.get_content())[:20000]
    except (LookupError, UnicodeError, KeyError):
        return "[Message content could not be decoded; inspect it in your mail client.]"


def ingest_message(store, raw, received_at=None):
    message = email.message_from_bytes(raw, policy=policy.default)
    sender = parseaddr(message.get("From", ""))[1].lower()
    try:
        sender = email_address(sender)
    except WorkflowError:
        return "ignored"
    references = " ".join(str(message.get(h, "")) for h in ("In-Reply-To", "References"))
    ids = re.findall(r"<[^<>\s]+>", references)
    parent = None
    for identifier in reversed(ids):
        parent = store.db.execute("SELECT * FROM messages WHERE message_id=? AND status IN ('sent','sending','uncertain')", (identifier,)).fetchone()
        if parent:
            break
    if parent is None:
        parent = store.db.execute("SELECT * FROM messages WHERE recipient=? AND status IN ('sent','sending','uncertain') ORDER BY created_at DESC LIMIT 1", (sender,)).fetchone()
    body = plain_body(message)
    automated = str(message.get("Auto-Submitted", "no")).lower() != "no" or bool(message.get("X-Autoreply")) or str(message.get("Precedence", "")).lower() in ("bulk", "list", "junk")
    bounce = message.get_content_type() == "multipart/report" or sender.split("@", 1)[0] in ("mailer-daemon", "postmaster")
    if parent is None and bounce:
        # Delivery-status parts often carry the original address without References.
        recipients = re.findall(r"Final-Recipient:\s*[^;\r\n]+;\s*([^\s\r\n]+)", raw.decode("utf-8", errors="replace"), flags=re.I)
        for recipient in recipients:
            parent = store.db.execute("SELECT * FROM messages WHERE recipient=? AND status IN ('sent','sending','uncertain') ORDER BY created_at DESC LIMIT 1", (recipient.lower(),)).fetchone()
            if parent:
                break
    if parent is None:
        return "ignored"
    # Never send acknowledgements to a different person solely because they knew a Message-ID.
    matching_sender = sender == parent["recipient"]
    # Only inspect the newest text, excluding ordinary quoted email content.
    top = re.split(r"(?im)^\s*(?:On .+wrote:|From:|>).*", body, maxsplit=1)[0].lower()
    if bounce:
        category = "bounce"
    elif matching_sender and any(phrase in top for phrase in ("unsubscribe", "remove me", "stop emailing", "do not contact", "don't contact", "no further emails")):
        category = "opt_out"
    elif automated:
        category = "automated"
    elif matching_sender and any(phrase in top for phrase in ("not hiring", "no openings", "not moving forward", "unable to offer", "not a fit", "no capacity")):
        category = "rejection_candidate"
    else:
        category = "needs_review"
    identifier = str(message.get("Message-ID", "")).strip() or "sha256:" + digest(raw.hex())
    if received_at is None:
        try:
            dated = parsedate_to_datetime(str(message.get("Date", "")))
            received_at = stamp(min(now(), dated)) if dated.tzinfo else stamp()
        except (ValueError, TypeError, OverflowError):
            received_at = stamp()
    else:
        received_at = stamp(min(now(), parse_time(received_at)))
    with store.transaction():
        if store.db.execute("SELECT 1 FROM incoming WHERE id=?", (identifier,)).fetchone():
            return "duplicate"
        store.db.execute("""INSERT OR IGNORE INTO incoming
            (id,domain,parent_id,sender,subject,body,received_at,category) VALUES (?,?,?,?,?,?,?,?)""", (
                identifier, parent["domain"], parent["id"], sender, str(message.get("Subject", ""))[:500], body, received_at, category))
        # Any response stops all queued outbound work for this company until reviewed.
        store.db.execute("UPDATE messages SET status='cancelled',approval_hash=NULL WHERE domain=? AND status='draft'", (parent["domain"],))
        if category in ("opt_out", "bounce"):
            store.suppress(parent["domain"], category)
        store.audit("inbound_observed", {"id": identifier, "domain": parent["domain"], "category": category})
    return category


def confirm_human_rejection(store, config, event_id):
    with store.transaction():
        event = store.db.execute("SELECT * FROM incoming WHERE id=?", (event_id,)).fetchone()
        if not event or event["category"] not in ("rejection_candidate", "needs_review", "human_rejection"):
            raise WorkflowError("This event is not eligible for a human rejection acknowledgement.")
        parent = store.message(event["parent_id"])
        if event["sender"] != parent["recipient"]:
            raise WorkflowError("The sender differs from the original contact; review it in your mail client.")
        if store.suppression(event["domain"], parent["recipient"]):
            raise WorkflowError("Suppressed recipients receive no acknowledgements.")
        effective = config["delivery"].get("ack_effective_after") or store.meta("created_at")
        if parse_time(event["received_at"]) < parse_time(effective):
            raise WorkflowError("This response predates the acknowledgement rule.")
        store.db.execute("UPDATE incoming SET category='human_rejection',human_confirmed=1 WHERE id=?", (event_id,))
        body = "Thanks for taking the time to reply. I appreciate you letting me know.\n\n" + config["profile"]["signature"]
        return store.draft(config, event["domain"], event["sender"], "acknowledgement",
            "Re: " + parent["subject"].removeprefix("Re: "), body,
            auto_eligible=config["delivery"]["auto_ack_human_rejections"],
            parent_id=event_id, in_reply_to=event_id if event_id.startswith("<") else parent["message_id"])


def sync_imap(store, limit=200):
    """UID cursor advances only after each message commits. BODY.PEEK does not mark read."""
    host, user, password = (env_required(k) for k in ("IMAP_HOST", "IMAP_USERNAME", "IMAP_PASSWORD"))
    folder = os.environ.get("IMAP_FOLDER", "INBOX")
    key = "imap:" + digest([host, user, folder])
    processed = 0
    # Invalidate first; an interrupted or partial pass cannot authorize a send.
    store.set_meta("inbox_synced_at", "")
    try:
        with imaplib.IMAP4_SSL(host, int(os.environ.get("IMAP_PORT", "993")), ssl_context=ssl.create_default_context(), timeout=30) as client:
            client.login(user, password)
            status, _ = client.select(folder, readonly=True)
            if status != "OK":
                raise WorkflowError("Could not select the configured IMAP folder.")
            validity = client.response("UIDVALIDITY")[1]
            validity = validity[0].decode() if validity and validity[0] else ""
            if not validity:
                raise WorkflowError("IMAP UIDVALIDITY is unavailable; cursor cannot be trusted.")
            if store.meta(key + ":validity") != validity:
                store.set_meta(key + ":cursor", "0")
                store.set_meta(key + ":validity", validity)
            cursor = int(store.meta(key + ":cursor") or "0")
            status, values = client.uid("search", None, "UID", f"{cursor + 1}:*")
            if status != "OK":
                raise WorkflowError("IMAP message search failed.")
            uids = sorted(int(uid) for uid in b" ".join(values or []).split() if int(uid) > cursor)
            for uid in uids[:limit]:
                status, parts = client.uid("fetch", str(uid), "(INTERNALDATE BODY.PEEK[])")
                payloads = [part[1] for part in (parts or []) if isinstance(part, tuple) and isinstance(part[1], bytes)]
                if status != "OK" or len(payloads) != 1:
                    raise WorkflowError("IMAP fetch was incomplete; the sync cursor was not advanced.")
                if len(payloads[0]) > 5000000:
                    raise WorkflowError("An oversized message needs manual review before inbox sync can continue.")
                fetch_header = next(part[0] for part in parts if isinstance(part, tuple))
                match = re.search(rb'INTERNALDATE "([^"\r\n]+)"', fetch_header)
                if not match:
                    raise WorkflowError("IMAP receipt time is missing; the message needs manual review.")
                received_at = stamp(datetime.strptime(match[1].decode().strip(), "%d-%b-%Y %H:%M:%S %z"))
                ingest_message(store, payloads[0], received_at=received_at)
                store.set_meta(key + ":cursor", str(uid))
                processed += 1
            more = len(uids) > limit
            if not more:
                store.set_meta("inbox_synced_at", stamp())
            return {"processed": processed, "has_more": more}
    except WorkflowError:
        raise
    except Exception as exc:
        raise WorkflowError(f"Inbox sync failed ({type(exc).__name__}); sending remains held.") from None
