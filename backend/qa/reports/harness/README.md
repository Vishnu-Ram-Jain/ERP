# Silvix QA harness

Test-only scripts behind `SILVIX_COMPREHENSIVE_QA_REPORT.md`. They exercise a
**development** backend and database; never point them at production data.

| Script | What it does |
|---|---|
| `live_api_campaign.py <RUN_ID>` | Runs the live API campaign against the running backend. Creates `MANUAL-QA-AUTO-<run>` records (never cleaned up), checks the database read-only, and writes `evidence/live_api_results_<suffix>.json` plus a redacted HTTP log. |
| `isolated_campaign.py prepare/phase1/phase2` | Runs restart and tampering scenarios in-process against a **copy** of the development database. It refuses to run against `backend/silvix.db`. |
| `qa_secrets.py` | Credential loading and redaction shared by both scripts; also sanitises existing logs. |

## Credentials

No credentials are stored in the repository. Provide them through the environment:

| Variable | Meaning |
|---|---|
| `SILVIX_QA_ADMIN_USERNAME` | Admin account of the development backend (default `dev_admin`). |
| `SILVIX_QA_ADMIN_PASSWORD` | Its password. |
| `SILVIX_QA_ADMIN_PASSWORD_FILE` | Alternative to the variable above: path to a file holding the password (a bare value or a `password: <value>` line), kept outside version control. |
| `SILVIX_QA_USERS_FILE` | Where the live harness writes the passwords it generates for its QA users. Default: `backend/backups/qa_users_<suffix>.txt` (git-ignored). |
| `SILVIX_QA_BASE_URL` | Backend address (default `http://127.0.0.1:8000`). |

Create the admin account on your own development database (for example through
the user-management screen or your local seed) and choose its password yourself.

PowerShell, from `backend/`:

```powershell
$env:SILVIX_QA_ADMIN_PASSWORD = Read-Host "dev admin password"
.venv/Scripts/python.exe qa/reports/harness/live_api_campaign.py MANUAL-QA-AUTO-20261201-R1
```

## Evidence hygiene

- The live harness redacts passwords, tokens, cookies, authorization headers and
  other secret fields before writing the HTTP log.
- Older raw logs are sanitised with
  `python qa_secrets.py sanitize <raw.jsonl> <sanitized.jsonl> [<local-credential-file> ...]`.
  The command fails and removes its output if any listed secret value, JWT or
  unredacted secret field remains.
- Raw logs (`evidence/live_api_http_log_*.jsonl`) are git-ignored; only the
  `*.sanitized.jsonl` copies are committed.
- Never commit `backend/backups/`, credential files or `.env` files.
