# Validation

Version 1.0.1 contains the Windows compatibility fixes described in the [changelog](CHANGELOG.md).

| Check | Result |
|---|---|
| Offline tests with compatibility fixes, before version bump | 135 passed locally on Linux |
| Failed store initialization | Connection closure verified locally |
| Cross-platform CI | See [PR #1](https://github.com/Louis-Finegan/ScoutReachFlow/pull/1) for current results on Windows, Linux and macOS |
| Live OpenAI, Claude, Brave, SMTP and IMAP | Not verified with real accounts |

The tests use simulated provider responses and mail services. They cover discovery, evidence validation, independent review, approval, attachments, delivery reservations, reply handling and uncertain-send recovery.

The offline demo makes no real model calls and sends no email. The test results do not establish discovery accuracy, email deliverability, cost savings or a multi-agent performance advantage.

See [testing](docs/testing.md) for running the suite and controlled live integration checks.
