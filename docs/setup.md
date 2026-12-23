# Setup

Install ScoutReachFlow and run the offline demo using the [README](../README.md). Python 3.11+ is required. Windows installs the small `tzdata` dependency for time zones.

## Create a campaign

```bash
scoutreachflow init --directory campaign
# Alternative example:
scoutreachflow init --directory collaboration --example partnership
```

The configuration contains illustrative profile data. Replace it with accurate information before running real research. Read [configuration](configuration.md) before choosing criteria and locations.

## Model credentials

Use environment variables or a secret manager. The program does not load `.env` automatically. See [the environment example](../.env.example) for supported variables.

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
scoutreachflow run
```

**Windows PowerShell**

```powershell
$env:LLM_PROVIDER = 'openai'
$env:OPENAI_API_KEY = 'your-api-key'
$env:OPENAI_MODEL = 'your-model-id'
.\.venv\Scripts\python.exe -m scoutreachflow run
```

Replace the key and model variables with the corresponding Anthropic variables if using Claude. The same selected model serves both AI roles. API billing is separate from ChatGPT and Claude subscriptions. YC discovery does not need a search key; Brave requires `BRAVE_SEARCH_API_KEY`.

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
