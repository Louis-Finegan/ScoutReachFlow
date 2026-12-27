# Email and attachments

Sending is disabled by default. Keep it disabled until the campaign, sender, history and draft previews have been checked.

## Attach documents

Put your files in `campaign/attachments/` and set `delivery.attachments` to their filenames:

```json
"attachments": ["resume.pdf", "transcript.pdf"]
```

This folder is beside the selected configuration. Only listed files are included in initial outreach. Supported types: PDF, DOCX, TXT, PNG and JPG/JPEG, up to 5 files and 10 MiB combined. Empty files, unsafe names, symlinks and duplicate names are rejected.

Models do not read or receive your documents. Preview files contain the actual attachments, and approval binds their contents. Missing or changed files hold delivery; run `scoutreachflow run --refresh`, review the new preview and approve the new digest. Keep original files if you need to reconstruct older previews. Follow-ups and acknowledgements have no attachments.

## Mail accounts

Set the SMTP and IMAP variables in [the environment example](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/.env.example) using an account that permits authenticated SMTP/IMAP. Use the same mailbox as `profile.email`. Some providers require an app password. OAuth-only accounts require an adapter extension.

Before sending, import your prior contacts, applications, opt-outs and outstanding drafts:

```bash
scoutreachflow history-import path/to/history.csv
scoutreachflow history-confirm --note 'Checked prior contacts, applications and drafts.'
```

See [history.csv](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/examples/history.csv). If genuinely starting from scratch, record that fact. For a replacement campaign, first export using `history-export`. The ledger cannot infer history outside the campaign or company aliases across domains. Preserve the existing ledger and import previous contact and suppression history when upgrading or creating a separate campaign. Version 1.0.2 requires refreshed source evidence and new approval for unsent drafts prepared under the older retrieval policy.

## Review and send

```bash
scoutreachflow export
scoutreachflow edit DRAFT_ID --body-file revised-message.txt
scoutreachflow export
scoutreachflow approve DRAFT_ID --digest FULL_DIGEST_FROM_REPORT
```

Editing is optional. Edits invalidate previous approval; modifying an exported preview does not edit the database. Review every draft and attachment before approval.

When ready, set `delivery.enabled` to `true`. `manual` mode requires exact approval; the explicitly selected `bounded_auto` mode permits eligible unedited drafts after independent review, within the same policy checks.

```bash
scoutreachflow send          # preview
scoutreachflow send --live   # real delivery
```

The live command checks inbox freshness and limits. It drains up to 200 inbox messages per sync; repeat `sync-inbox` until the backlog is clear. Use the folder receiving relevant replies. SMTP acceptance does not guarantee inbox delivery or a Sent-folder copy.

## Delivery settings

| Field | Default | Purpose |
|---|---|---|
| `enabled` | false | Enable actual sending |
| `mode` | manual | Manual approval or bounded_auto |
| `attachments` | [] | Initial-email filenames |
| `daily_send_limit` | 10 | Total daily attempts |
| `daily_new_company_limit` | 5 | Daily initial outreach attempts |
| `timezone` | America/New_York | Local-day and send window |
| `weekdays` | [0,1,2,3,4] | Monday = 0 |
| `send_hours` | [9,17] | Inclusive start, exclusive end |
| `followup_after_days` | 7 | Earliest single follow-up |
| `require_inbox_sync` | true | Require a fresh complete inbox sync |
| `inbox_max_age_minutes` | 15 | Maximum age of complete sync |
| `auto_ack_human_rejections` | false | Automatic thanks only after human confirmation in bounded mode |
| `ack_effective_after` | null | Earliest eligible reply, default state creation |

Keep inbox sync enabled unless an alternative integration imports and reconciles replies. Limits are local campaign allowances, not provider limits.

## Replies and follow-ups

A linked response, including an out-of-office message, cancels pending outreach. Opt-outs and bounces suppress the company. At most one follow-up can be queued for unanswered, eligible outreach. Review human-rejection candidates before confirming them.

```bash
scoutreachflow sync-inbox
scoutreachflow export
scoutreachflow confirm-rejection EVENT_ID
scoutreachflow followups
```

A confirmed rejection queues one brief acknowledgement; it follows normal approval rules unless automatic acknowledgements are explicitly enabled.

## Scheduling and recovery

Use a persistent local machine or volume and one state database per campaign. `cycle` combines research, follow-up preparation and export; `cycle --live` also syncs and dispatches. See [cron example](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/examples/crontab.example). There is no built-in scheduler.

Uncertain or interrupted sends consume allowance and are not retried automatically. Check provider records before resolving:

```bash
scoutreachflow resolve DRAFT_ID --delivered yes --note 'Provider confirms acceptance.'
```

Use `--delivered no` only if evidence confirms no acceptance; the draft then needs fresh approval.
