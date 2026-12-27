# Release notes

See [published releases](https://github.com/Louis-Finegan/ScoutReachFlow/releases) for release downloads, and the [release notes](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/RELEASE_NOTES.md) for details and known limitations.

## Validation

For v1.0.2, 129 offline tests passed locally on Linux with Python 3.12 and 3.13. The installed demo and strict documentation build passed, as did [all nine cross-platform CI jobs](https://github.com/Louis-Finegan/ScoutReachFlow/actions/runs/52127723372) for the v1.0.2 code changes. The test suite changed from 135 to 129 after the legacy discovery adapter was removed and regression tests were added. On the v1.0.1 pull request, Linux and Windows checks passed for Python 3.11–3.13; macOS 3.11 passed. The other macOS jobs were cancelled and remain unverified. Live model and mail integrations require separate validation. See the [validation report](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/VALIDATION.md) and [PR #1](https://github.com/Louis-Finegan/ScoutReachFlow/pull/1).

## Changelog

--8<-- "CHANGELOG.md:2:"
