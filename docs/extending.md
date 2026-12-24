# Extending ScoutReachFlow

The built-in services implement small interfaces. Keep provider-specific logic in adapters rather than changing the coordinator.

| Boundary | Contract |
|---|---|
| Discovery | `search(query, count=10)` returns URLs, titles and optional discovery provenance |
| Retrieval | `fetcher(domain)` returns dated sources and errors |
| Model | `identity` and `complete(system, packet, schema, output_limit)` return a result and usage |
| Mail | `send(EmailMessage)` returns an acceptance receipt or raises |
| Inbox | Import raw messages through `ingest_message`; record complete sync only after all relevant input is drained |

Discovery is selected in `web.create_discovery`; model providers are selected in `agents.create_provider`. Use identities that incorporate settings affecting results. Discovery provenance is not company evidence.

Model usage includes total input and output tokens; cached reads and writes are subsets of total input. Enforce output caps and retain uncertain usage reservations. Do not retry ambiguous sends.

For library use, load config with `core.load_config(path)`, lock the campaign with `coordinator_lock` as the CLI does, and call `Store.approve(id, digest, config=config)` for attachment-aware approval. Keep SQLite writes in the coordinator and retrieval workers read-only.

Possible extensions include OAuth mail login, additional discovery services, company alias matching and a user interface. These are not included in version 1.0.1.
