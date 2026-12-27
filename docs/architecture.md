# Architecture

ScoutReachFlow uses one deterministic coordinator and two AI roles.

![Workflow overview](diagrams/workflow.jpg)

| Role | Responsibility |
|---|---|
| Coordinator | Plans work, checks history, applies limits and writes state |
| Researcher | Assesses company sources against configured criteria |
| Reviewer | Independently assesses the original sources |
| Tools | Discovery, retrieval, template assembly and email operations |
| Human | Configures campaigns, approves drafts and resolves uncertain sends |

## Research and review

The coordinator builds a bounded company list and checks contact history before retrieving pages. Retrieval workers return page text, timestamps and content fingerprints; they do not write campaign state.

Each model assessment includes a published contact, a short product quotation and pass/fail/unknown results with evidence. The address must match a complete email address in the retrieved company source, not a partial string or a guessed address. A valid source quotation is not proof of correct interpretation. Missing evidence holds the candidate. A cited failure excludes it.

The independent reviewer sees the original source packet, not the researcher's conclusion. Disagreement or unknowns hold the candidate. Manual review mode skips the second model call and requires human approval. The deterministic writer assembles the approved profile claims and source-backed product description.

## State

| Table | Contents |
|---|---|
| `meta` | Campaign fingerprint and inbox cursor |
| `companies` | Evidence, assessments and decisions |
| `cache` | Discovery, page and model results |
| `messages` | Drafts, content digests, attachment manifests and status |
| `attempts` | Send reservations and results |
| `incoming` | Linked replies and review classifications |
| `suppressions` | Blocked domains and addresses |
| `audit` | Decisions, usage and delivery events |

SQLite transactions and a process lock serialize local coordinators. Network calls are outside transactions. One initial message per company domain is enforced within the campaign. Expired cache entries can be cleared separately without removing contact history or suppressions; see [privacy](privacy.md).

## Delivery states

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> sending: Approval and policy checks
  draft --> cancelled: Reply or suppression
  sending --> sent: SMTP accepts
  sending --> uncertain: Failure or disconnect
  uncertain --> sent: Acceptance confirmed
  uncertain --> draft: Not sent confirmed
  sending --> sent: Interrupted send reconciled
  sending --> draft: Interrupted send confirmed unsent
```

A committed send reservation precedes SMTP. Approval includes attachment contents; the bytes checked before sending are the bytes passed to the transport. Neither `sending` nor `uncertain` is retried automatically.

IMAP tracks UID and UIDVALIDITY, reads without marking messages read and invalidates freshness on an incomplete sync. Replies match message IDs or exact sender addresses. Corporate aliases and unrelated mailboxes require separate reconciliation.

## Cost and scope

Retrieval can run concurrently; research and review use at most two model requests per new company. Exact model results are cached separately by provider, model, input and schema. Reports record usage when returned by the provider. No benchmark has established a multi-agent accuracy or cost advantage.
