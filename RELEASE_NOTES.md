# ScoutReachFlow v1.0.1

A patch release addressing Windows compatibility issues found in the initial release.

## Fixes

- Close SQLite connections when campaign store initialization fails, including configuration mismatch errors.
- Read UTF-8 reports explicitly in attachment tests to avoid Windows code-page errors.

No new features or configuration changes are required.

## Getting started

Follow the [README](README.md) and [setup guide](docs/setup.md).

## Validation

See [validation](VALIDATION.md) for verified results and [PR #1](https://github.com/Louis-Finegan/ScoutReachFlow/pull/1) for the latest cross-platform CI status. Live model and mail integrations require separate validation.

## Known limitations

- YC discovery is limited to its directory and configured page window; the public endpoint has no supported developer contract.
- Retrieval supports public static company pages, not JavaScript-rendered sites or external ATS pages.
- Email addresses must be published on retrieved company pages; deliverability is not verified.
- Independent review can still share model errors. Human approval is the default.
- SMTP acceptance is not a guarantee of inbox delivery; uncertain sends require manual reconciliation.
