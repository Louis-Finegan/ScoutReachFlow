# Validation

## Version 1.0.2

| Check | Result |
|---|---|
| Offline regression suite | 129 passed locally on Linux with Python 3.12 and 3.13 |
| Installed console and module entry points | Both report version 1.0.2 |
| Installed offline demo and repeat run | Passed; the repeat run produced no new drafts |
| Documentation | Strict MkDocs build passed locally |
| Cross-platform CI | Pending final checks in [PR #2](https://github.com/Louis-Finegan/ScoutReachFlow/pull/2) |
| Live model, search and mail providers | Not verified with real accounts |

The test count changed because obsolete adapter-specific tests were removed and
supported discovery and safety regressions were added.

## Version 1.0.1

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
