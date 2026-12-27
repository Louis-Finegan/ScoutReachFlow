# ScoutReachFlow v1.0.2

A maintenance release focusing on supported discovery, contact verification, local data handling and documentation.

## Changes

- Remove the legacy Y Combinator discovery adapter. Use Brave Search or manually supplied company seeds.
- Strengthen the published-contact verification checks and local campaign state protection.
- Provide expired-cache cleanup while preserving contact history and suppressions.
- Introduce the documentation website with setup, configuration, architecture and privacy guides.

Email delivery remains disabled by default. Manual approval remains the default delivery mode.

## Upgrade

Follow the [configuration guide](docs/configuration.md#discovery) to replace legacy discovery settings. Preserve your existing campaign database and contact history. Refresh previously prepared unsent drafts and review their new evidence and approvals before enabling delivery.

## Getting started

Follow the [README](README.md) and [setup guide](docs/setup.md).

## Validation

The 129 offline tests passed locally on Linux with Python 3.12 and 3.13. The installed offline demo and strict documentation build also passed. All nine cross-platform CI jobs passed for the v1.0.2 code changes. The test suite changed from 135 to 129 tests: 20 previous discovery tests were removed, seven supported-discovery tests replaced them and seven safety regression tests were added. See [validation](VALIDATION.md) and [PR #2](https://github.com/Louis-Finegan/ScoutReachFlow/pull/2) for the breakdown and latest CI checks. Live model and mail integrations require separate validation.

## Known limitations

- Retrieval supports public static company pages, not JavaScript-rendered sites or external ATS pages.
- Email addresses must be published on retrieved company pages; deliverability is not verified.
- Independent review can still share model errors. Human approval is the default.
- SMTP acceptance is not a guarantee of inbox delivery; uncertain sends require manual reconciliation.
- Local permissions do not encrypt campaign data. External providers have their own data policies.

**Full changelog:** [PR #2](https://github.com/Louis-Finegan/ScoutReachFlow/pull/2)
