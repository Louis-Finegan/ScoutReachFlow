# Configuration

Running `scoutreachflow init` creates a JSON configuration. Complete examples are in [career.json](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/examples/career.json) and [partnership.json](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/examples/partnership.json).

## Profile and target

| Section | Purpose |
|---|---|
| `profile` | Sender, background, offer, goal, availability and signature |
| `profile.authorization_statement` | Verified authorisation wording, or an empty string |
| `target.queries` | Product or industry search terms |
| `target.criteria` | Conditions requiring explicit company-source evidence |
| `target.exclude_domains` | Companies to exclude |
| `target.discovery_skip_domains` | Directories and other non-target domains |
| `message` | Subject, opening, question and opt-out line |

All criteria are mandatory. A company can be suitable for an enquiry without advertising a vacancy. Add explicit criteria for a listed role, pay, start date, worksite or eligibility when required. An unsupported condition remains unknown.

## Discovery

!!! note "Upgrading from v1.0.0 or v1.0.1"
    The legacy Y Combinator discovery adapter has been removed. Replace the entire `discovery` object with the Brave configuration below (or omit the object to use the default). Keep your existing campaign state and contact history when the profile, target and message are unchanged. Former directory-specific filters (such as company size, hiring status and structured location) are not equivalent to Brave search. Adapt your queries and required evidence criteria where necessary. If this changes the campaign fingerprint, create a new state only after exporting and importing prior contact history. Refresh source evidence and review/approve unsent drafts again before enabling delivery.

For web discovery with the supported Brave Search API:

```json
"discovery": {
  "provider": "brave"
}
```

Set `BRAVE_SEARCH_API_KEY` and use relevant locations in the target queries and criteria. Search results do not establish a staffed office, contact or qualifying role.

Explicit seeds bypass search:

```bash
scoutreachflow run --seeds examples/seeds.json
```

Provide a JSON array of objects containing `domain` and optional `name`. Use your own verified company seeds for real research; the example is illustrative. Explicit seeds do not require a Brave Search key, but live model requests still require the configured model credentials. Search does not fall back automatically.

## Research

| Field | Default | Meaning |
|---|---:|---|
| `review_mode` | independent | Separate model review, or manual human review |
| `max_companies_per_run` | 5 | Total new and refreshed companies across all locations |
| `max_queries_per_run` | 2 | Discovery queries per run |
| `max_pages_per_company` | 3 | Content pages per company |
| `max_page_chars` | 3500 | Retained characters per page |
| `max_model_calls` | 10 | Combined research and review calls |
| `max_run_tokens` | 80000 | Conservative per-run token allowance |
| `max_output_tokens` | 1800 | Maximum output per call |
| `io_workers` | 3 | Concurrent retrieval workers |
| `page_cache_hours` | 24 | Page cache lifetime |
| `model_cache_hours` | 168 | Model result cache lifetime |
| `max_source_age_hours` | 72 | Maximum source age at drafting and sending |
| `recheck_days` | 14 | Normal research cooldown |

Token admission uses conservative byte-based estimates and actual provider usage where available, not an exact billing cap. When limits are reached, remaining work is deferred.

## Changing a campaign

Discovery filters, budgets and delivery settings can change without replacing campaign history. Changes to the profile, targets (including queries and criteria), message or review mode require a fresh campaign state with prior contact history imported.

`scoutreachflow run --refresh` refreshes sources and regenerates unsent drafts; it may replace edits and revoke approvals. The selected model can change without replacing the ledger, but changing it does not automatically reassess drafts.

See [email and attachments](delivery.md) for the `delivery` settings.
