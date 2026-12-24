# Changelog

## 1.0.1

### Fixed

- Close SQLite connections if campaign store initialization fails, preventing locked database files on Windows.
- Read generated reports explicitly as UTF-8 in attachment tests for cross-platform compatibility.

## 1.0.0

Initial public release of ScoutReachFlow.

### Discovery and research

- Y Combinator discovery with location, company size and hiring filters, plus optional Brave Search and manual company seeds.
- Configurable profiles and evidence-based screening criteria.
- OpenAI and Claude research and independent review, with caching and configurable usage limits.

### Outreach

- Personalised email drafts using published contacts and company evidence.
- Optional attachments with preview and content verification.
- Manual approval by default; bounded automatic delivery as an explicit option.
- SMTP delivery, IMAP reply handling, contact suppression and one eligible follow-up.
- Persistent campaign history and explicit recovery of uncertain delivery attempts.

### Developer tools

- Command-line interface, offline demonstration and example campaigns.
- Automated tests and CI configuration for Windows, macOS and Linux.
- Workflow diagrams, documentation and MIT license.
