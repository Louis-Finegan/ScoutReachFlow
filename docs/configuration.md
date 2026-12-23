# Configuration

Running `scoutreachflow init` creates a JSON configuration. Complete examples are in [career.json](../examples/career.json) and [partnership.json](../examples/partnership.json).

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

```json
"discovery": {
  "provider": "yc",
  "max_pages_per_query": 2,
  "status": "Active",
  "locations": ["Boston", "New York", "San Francisco"],
  "max_team_size": 200,
  "hiring_only": false
}
```

The location list matches **any** term in YC location or region metadata, case-insensitively. An empty list disables this filter. Update any location-specific criterion to match your target cities. Team-size filtering excludes unknown or zero sizes when a limit is set. The hiring badge is not proof of a qualifying vacancy.

YC searches a bounded set of the first 1–10 pages per query. Repeated runs revisit that window, skipping prior contacts; they do not automatically advance pages. Results are cached for six hours. YC directory metadata is used for discovery, not evidence of an office, contact or role. The public endpoint is not a documented supported developer API.

Use `"provider": "brave"` with `BRAVE_SEARCH_API_KEY` for broader web discovery; YC-specific filters do not apply. Explicit seeds bypass search:

```bash
scoutreachflow run --seeds examples/seeds.json
```

Use your own verified company seeds for real research; the example is illustrative. Discovery providers do not fall back automatically.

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
