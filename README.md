# ScoutReachFlow

ScoutReachFlow is a Python command-line tool for finding companies, assessing their suitability and preparing personalised outreach emails. It uses two AI roles for research and independent review, coordinated by a local Python application.

## Features

- Discover startups through Y Combinator or Brave Search.
- Configure your own profile, locations, research criteria and message.
- Check company websites for evidence and published email addresses.
- Research and review with OpenAI or Claude.
- Preview personalised emails and optionally attach documents.
- Manage contact history, approvals, delivery limits and replies.

## Workflow

![ScoutReachFlow workflow](docs/diagrams/workflow-detailed.jpg)

The researcher assesses company evidence; the reviewer examines the same sources independently. The coordinator manages the remaining steps, including drafting, record keeping and delivery.

## Getting started

Requires Python 3.11 or later. Open a terminal in the project directory.

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
scoutreachflow demo
```

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m scoutreachflow demo
```

The demo uses fictional companies and runs entirely offline. View the results in `demo-run/reports/report.md`.

To create a campaign, run:

```bash
scoutreachflow init --directory campaign
```

Edit `campaign/config.json`, then configure your chosen model provider using the [setup guide](docs/setup.md). On Windows, use `.\.venv\Scripts\python.exe -m scoutreachflow` in place of `scoutreachflow` if the environment is not activated.

```bash
scoutreachflow run
scoutreachflow export
```

Review the results and email previews in `campaign/reports/`. Research does not send emails. Delivery is disabled by default.

## Documentation

| Guide | Contents |
|---|---|
| [Setup](docs/setup.md) | Installation, API keys and first campaign |
| [Configuration](docs/configuration.md) | Locations, search criteria, model and research limits |
| [Email and attachments](docs/delivery.md) | Preview, approval, delivery, replies and scheduling |
| [Architecture](docs/architecture.md) | AI roles, coordinator, data flow and storage |
| [Extending the tool](docs/extending.md) | Adapter interfaces and integration points |
| [Testing](docs/testing.md) | Offline tests and live validation |
| [Security](SECURITY.md) | Handling credentials, documents and contact data |

## Release

Version 1.0.0. See the [release notes](RELEASE_NOTES.md) and [validation report](VALIDATION.md) for what is included and what has been tested. Live model and mail connections require separate validation.

[MIT License](LICENSE)
