# Validation

Version 1.0.0 was checked locally on Linux with Python 3.12.16.

| Check | Result |
|---|---|
| Full offline test suite | 135 passed |
| Offline CLI demo | One ready draft, one exclusion and two holds |
| Repeat demo | No additional outcomes or model calls |
| CLI version | ScoutReachFlow 1.0.0 |
| Native Windows / macOS | CI configured; results pending |
| Live YC directory | Earlier read-only smoke check passed; not repeated for this documentation revision |
| Live OpenAI, Claude, Brave, SMTP and IMAP | Not verified with real accounts |

The tests use simulated provider responses and mail services. They cover discovery, evidence validation, independent review, approval, attachments, delivery reservations, reply handling and uncertain-send recovery.

The demo made no real model calls or sent emails. The test results do not establish discovery accuracy, email deliverability, cost savings or a multi-agent performance advantage.

See [testing](docs/testing.md) for running the suite and controlled live integration checks.
