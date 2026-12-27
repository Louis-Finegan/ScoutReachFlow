# Changelog

## 1.0.2

### Changed

- Use the supported Brave Search API for web discovery; remove the legacy Y Combinator adapter. Explicit company seeds remain available without a search key.
- Improve published-contact verification and local state handling.
- Add an expired-cache cleanup command with preview by default, preserving outreach history and suppression records.
- Add the documentation website, project branding and privacy guidance.

### Upgrade

Replace the legacy discovery configuration with the Brave Search configuration documented in [the configuration guide](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/docs/configuration.md), or supply verified manual company seeds. Preserve the existing campaign history. Refresh unsent drafts and review new evidence before enabling delivery. Email delivery remains disabled by default; manual approval remains the default delivery mode.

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
