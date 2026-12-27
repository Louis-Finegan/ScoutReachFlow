# Security

## Credentials and private data

Keep API keys and mailbox passwords in environment variables or a secret manager. Do not commit credentials, campaign configurations, SQLite state, contacts, documents or email previews. Those files are local and are not encrypted by ScoutReachFlow. On POSIX, the application restricts newly created campaign files and designated directories to the owner and tightens permissions on existing state files and their SQLite sidecars where supported. On Windows, use an account-private folder and restrict access through Windows filesystem permissions. No application-level encryption or protection against privileged users is provided. See `PRIVACY.md` for retention and provider data handling.

Model requests include configured profile information and bounded public source text, not mailbox credentials, inbox bodies or attachment contents. The chosen provider's data policies still apply. API requests require HTTPS and reject redirects.

## Research

Retrieved pages and inbound messages are untrusted input. Retrieval is limited to public HTTPS company pages, checks DNS and redirect destinations, and respects robots.txt. It skips unsupported content and does not execute page scripts.

Exact email address matching against retrieved company sources, schema and quotation checks reduce unsupported claims but do not prevent all prompt injection or interpretation errors. Independent model review is not a guarantee of accuracy.

## Delivery

Manual approval is the default. The sender checks history, freshness, recipient evidence, suppressions, quotas and exact draft content before delivery. Mail uses authenticated TLS. Uncertain sends require explicit reconciliation.

Only explicitly selected local attachments are sent; paths and file size/count are checked. The attachment manifest is bound to the approved message and verified again before sending.

Use conservative limits, respect opt-outs and applicable rules, and back up your campaign database safely (stop the process or use SQLite's backup API). Do not publish private reports as issue attachments.

## Reporting

Report security issues privately to the repository maintainer. Avoid including real credentials, contacts, inbox contents or campaign files.

The offline security tests cover selected failure cases; this is not an external penetration test or a complete dependency-vulnerability assessment.
