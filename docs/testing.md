# Testing

No model keys or mailbox credentials are required for offline tests. Tests use fictional data and simulated external services.

Install as described in the [README](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/README.md).

**macOS / Linux**

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m unittest discover -s tests -p test_e2e.py -v
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_e2e.py -v
```

The focused suite exercises the CLI with both model adapters, including draft approval, attachment refresh, captured mail delivery, replies, opt-outs and uncertain-send recovery. An OS-specific symlink test can skip if symlinks are unavailable.

CI runs Python 3.11, 3.12 and 3.13 on Linux, Windows and macOS. See [validation](https://github.com/Louis-Finegan/ScoutReachFlow/blob/main/VALIDATION.md) for observed results.

## Live checks

Before unattended use:

1. Verify model access and company retrieval with delivery disabled.
2. Use a controlled self-mailbox SMTP/IMAP check to confirm authentication and reply handling.
3. Include a fictional attachment and verify the received bytes.
4. Review the real campaign's evidence, previews, history and limits before enabling live delivery.

The live check must not redirect real outreach drafts to an arbitrary personal address or bypass published-contact checks. The demo and offline fixture receipts are not evidence of real provider delivery.
