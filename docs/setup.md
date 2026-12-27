# Setup

Python 3.11+ is required. Windows installs the small `tzdata` dependency for time zones. Open a terminal in the [project directory](https://github.com/Louis-Finegan/ScoutReachFlow) after cloning or downloading the source.

## Install and try the offline demo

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

The demo uses fictional companies, makes no model calls and sends no email. Review `demo-run/reports/report.md` before proceeding.

## Create a campaign

!!! warning "Before running research"
    Review [discovery and migration](configuration.md#discovery). Use Brave Search or verified manual seeds; keep delivery disabled.

```bash
scoutreachflow init --directory campaign
# Alternative example:
scoutreachflow init --directory collaboration --example partnership
```

The configuration contains illustrative profile data. Replace it with accurate information before running real research. Read [configuration](configuration.md) before choosing criteria and locations.

## Model credentials

Use environment variables or a secret manager. The program does not load `.env` automatically. See [the environment example](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/.env.example) for supported variables.

| Provider | `LLM_PROVIDER` | API key | Model ID |
|---|---|---|---|
| OpenAI | `openai` | `OPENAI_API_KEY` | `OPENAI_MODEL` |
| Claude | `anthropic` | `ANTHROPIC_API_KEY` | `ANTHROPIC_MODEL` |

Choose an available API model that supports structured JSON output.

**macOS / Linux**

```bash
export LLM_PROVIDER=openai
export OPENAI_API_KEY='your-api-key'
export OPENAI_MODEL='your-model-id'
export BRAVE_SEARCH_API_KEY='your-search-api-key'
scoutreachflow run
```

**Windows PowerShell**

```powershell
$env:LLM_PROVIDER = 'openai'
$env:OPENAI_API_KEY = 'your-api-key'
$env:OPENAI_MODEL = 'your-model-id'
$env:BRAVE_SEARCH_API_KEY = 'your-search-api-key'
.\.venv\Scripts\python.exe -m scoutreachflow run
```

Replace the key and model variables with the corresponding Anthropic variables if using Claude. The same selected model serves both AI roles. API billing is separate from ChatGPT and Claude subscriptions. Brave Search requires `BRAVE_SEARCH_API_KEY`; set it before running web discovery. Alternatively use `scoutreachflow run --seeds path/to/companies.json` with verified company seeds, which bypasses search.

## Review a research run

```bash
scoutreachflow export
scoutreachflow status
```

The Markdown report summarises decisions; the JSON report includes supporting evidence. Review the exported `.eml` previews before enabling [email delivery](delivery.md).

Use global flags before subcommands when running a different campaign:

```bash
scoutreachflow --config collaboration/config.json run
```

For offline testing, use `scoutreachflow demo`. Regular `run` and `cycle` commands can incur API costs even when sending is disabled.
