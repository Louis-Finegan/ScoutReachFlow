# Contributing

Use Python 3.11+ and follow the [testing guide](docs/testing.md).

- Keep provider-specific logic in adapters.
- Use fictional domains, synthetic messages and offline fixtures in tests.
- Add tests for changes to evidence, approval, delivery, history or inbox handling.
- Do not use paid APIs or real mailboxes in automated tests.
- Keep generated campaign files, documents and secrets out of Git.

Before opening a pull request, run the full suite and review the changed files.
