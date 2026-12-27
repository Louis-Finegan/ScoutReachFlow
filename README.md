<p align="center">
  <img src="docs/assets/srf-logo.svg" alt="ScoutReachFlow logo" width="130" />
</p>

<h1 align="center">ScoutReachFlow</h1>

<p align="center">
  <a href="https://github.com/Louis-Finegan/ScoutReachFlow/releases/latest"><img src="https://img.shields.io/github/v/release/Louis-Finegan/ScoutReachFlow?label=release" alt="Latest release" /></a>
  <a href="https://github.com/Louis-Finegan/ScoutReachFlow/actions/workflows/ci.yml"><img src="https://github.com/Louis-Finegan/ScoutReachFlow/actions/workflows/ci.yml/badge.svg?branch=main" alt="Tests" /></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.11%2B-blue.svg" alt="Python 3.11+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-gold.svg" alt="MIT License" /></a>
  <a href="docs/setup.md"><img src="https://img.shields.io/badge/docs-get%20started-blue.svg" alt="Documentation" /></a>
</p>

ScoutReachFlow is an open-source workflow for opportunity scouting, company research and outreach.

## Motivation

I built ScoutReachFlow during my search for graduate training opportunities in the United States. Researching potential employers, particularly startups, checking their suitability and preparing individual outreach emails became a time-consuming part of the process.

The aim of ScoutReachFlow is to make that process easier to repeat and manage, while keeping the user in control of which companies are contacted and what is sent.

Although the project began with a job search, the workflow can also be configured for research collaborations, partnerships and other forms of professional outreach.

## Features

- Search for companies using configurable locations and research criteria.
- Verify company information and publicly listed contact addresses.
- Use separate AI research and review roles.
- Prepare, edit and preview personalised emails with optional document attachments.
- Maintain local contact history, track replies and prevent duplicate outreach.
- Review drafts before delivery, with configurable sending limits.

## How it works

![ScoutReachFlow workflow](docs/diagrams/workflow-detailed.jpg)

The researcher assesses company evidence against the configured criteria. The reviewer independently examines the same source material. A local Python coordinator manages discovery, contact history, drafting, approvals and delivery.

The two AI roles can use OpenAI or Claude. ScoutReachFlow stores campaign records locally, but configured model providers receive the profile and relevant public source text needed for research.

## Getting started

### Installation

Requires Python 3.11 or later. Clone the repository and enter the project directory:

```bash
git clone https://github.com/Louis-Finegan/ScoutReachFlow.git
cd ScoutReachFlow
```

**Linux / macOS**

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

The offline demo uses fictional companies, makes no model calls and sends no email. The results are saved to `demo-run/reports/report.md`.

### Configure your first campaign

```bash
scoutreachflow init --directory campaign
```

Edit `campaign/config.json` with your own profile, target locations and research criteria. Follow the [setup guide](docs/setup.md) to configure your chosen model provider and discovery method.

Use the supported Brave Search API or verified manual company seeds. The legacy Y Combinator adapter was removed in v1.0.2. See [configuration and migration](docs/configuration.md#discovery) when upgrading an existing campaign.

```bash
scoutreachflow run  # requires a Brave Search API key
scoutreachflow export
```

For manually sourced companies, use `scoutreachflow run --seeds path/to/companies.json` instead.

Open `campaign/reports/` to review the research results and email previews. Sending is disabled by default; configure and approve delivery separately using the [email guide](docs/delivery.md).

On Windows, use `.\.venv\Scripts\python.exe -m scoutreachflow` in place of `scoutreachflow` if the virtual environment is not activated.

ScoutReachFlow is free and open source. Live model and search APIs may incur charges from their respective providers.

## Documentation

| Guide | Description |
|---|---|
| [Setup](docs/setup.md) | Installation and first campaign |
| [Configuration](docs/configuration.md) | Profiles, locations and research criteria |
| [Email and attachments](docs/delivery.md) | Drafts, approvals and sending |
| [Architecture](docs/architecture.md) | AI roles, coordinator and state |
| [Extending the tool](docs/extending.md) | Provider adapters and integration points |
| [Testing](docs/testing.md) | Offline and live validation |
| [Security](SECURITY.md) | Credentials, data and safe delivery |
| [Privacy](PRIVACY.md) | Local state, provider requests and data retention |

## Contributing

Issues, suggestions and contributions are welcome. Read the [contribution guide](CONTRIBUTING.md) before opening a pull request.

Run the test suite from the project directory:

```bash
python -m unittest discover -s tests -v
```

Use offline fixtures rather than real contact data, credentials or live mailboxes when testing.

## Releases

See [GitHub Releases](https://github.com/Louis-Finegan/ScoutReachFlow/releases), the [changelog](CHANGELOG.md) and the [validation report](VALIDATION.md) for version history, tested behaviour and known limitations.

## License

ScoutReachFlow is released under the [MIT License](LICENSE).

Created by [Louis Finegan](https://github.com/Louis-Finegan).
