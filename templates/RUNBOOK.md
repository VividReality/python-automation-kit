# Runbook: {{PROJECT_NAME}}

## Health
- **Endpoint:** `GET /health` returns `{"ok": true, "dead_letters": <count>}`.
- **Logs:** structured JSON on stdout (Cloud Run: Logs Explorer; VPS: `journalctl -u {{SERVICE}}`). Personal data and secrets are redacted.

## Failure handling (built in)

| Failure | What happens automatically | What a human does |
|---|---|---|
| Temporary outage, 429 or 5xx from a connected service | Retried with exponential backoff (up to 4 attempts) | Nothing, unless alerts repeat |
| Bad credentials or other 4xx | Item goes to the dead-letter queue; an alert is sent | Fix the credential, then replay the DLQ |
| Invalid input (e.g. bad email) | Rejected with HTTP 422 and logged; nothing is written | Check the form or source system |
| Duplicate delivery of the same event | Ignored (idempotency key) | Nothing |
| One notification channel down | The other channels still deliver | Check the failing channel |

## Replaying the dead-letter queue
`python -m {{ENTRYPOINT}} replay-dlq`. This re-processes failed items and keeps only those that fail again.

## Common issues
- **Alerts stopped arriving:** check that the Slack webhook still exists and that the SMTP password hasn't expired.
- **Sheets writes fail with "unauthorized":** the Apps Script `SHARED_SECRET` doesn't match the environment value.
- **Schedules not running:** check Cloud Scheduler or cron logs, and confirm the server's timezone is UTC.
