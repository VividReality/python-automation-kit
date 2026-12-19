# Deployment Guide: {{PROJECT_NAME}}

> Run production in accounts owned by whoever operates the service, so access, billing and data stay with them. See `LIMITATIONS_AND_COSTS.md` for running costs.

## 0. Prerequisites
- [ ] A cloud account (Google Cloud, AWS, or a VPS provider), **or** an automation platform account (n8n, Make, Zapier) if the project runs as platform workflows.
- [ ] Accounts for each connected service (e.g. Google Workspace, HubSpot, Slack, Twilio, an SMTP provider). Give any collaborator the least privilege needed, and remove access they no longer need.
- [ ] Python 3.11+ where the code runs (standard library only; no `pip install` needed).

## 1. Configuration
All settings are environment variables; see `.env.example`. **Never commit real values.**
- **Production:** store secrets in the platform's secret manager (Google Secret Manager, AWS Secrets Manager / SSM, or a root-only env file on a VPS).
- **Local testing:** copy `.env.example` to `.env`. `.env` is git-ignored.

## 2. Choose a hosting option

### Option A: Google Cloud Run (webhook services) + Cloud Scheduler (scheduled jobs)
1. In the GCP project, enable the Cloud Run, Cloud Build, Secret Manager and Cloud Scheduler APIs.
2. Deploy from source (Python buildpacks do not need a Dockerfile; the scaffolded `Procfile` runs `python -m {{ENTRYPOINT}} serve --host 0.0.0.0 --port $PORT`):
   `gcloud run deploy {{SERVICE}} --source . --region <region> --no-allow-unauthenticated` (or `--allow-unauthenticated` for public webhook endpoints protected by HMAC signatures).
3. Map secrets: `--set-secrets KEY=secret-name:latest` for each secret.
4. **Durable state warning:** Cloud Run's filesystem is temporary. Anything kept on local disk (SQLite idempotency store, dead-letter queue, local CRM) is lost when an instance restarts. Before using Cloud Run, move that state to a durable store (e.g. Cloud SQL or Firestore) or choose Option B.
5. Scheduled jobs: create a Cloud Scheduler job that calls the service's job endpoint with an OIDC token.

### Option B: VPS with systemd + cron
1. Create a non-root user `automation`, then copy the project to `/opt/{{SERVICE}}`.
2. Put secrets in `/etc/{{SERVICE}}.env` (owner root, mode 600).
3. Install the `systemd` unit from `deploy/{{SERVICE}}.service`, then `systemctl enable --now {{SERVICE}}`.
4. Put an HTTPS reverse proxy in front (Caddy, or nginx with Let's Encrypt).
5. Scheduled jobs: a cron entry calling `python -m {{ENTRYPOINT}} run-due` (see the README).

### Option C: Automation platform (n8n / Make / Zapier)
- Use the platform's native nodes where they exist.
- For custom logic, call this service from an HTTP Request node. Keep the rules in the tested code; let the platform handle triggers and connections.
- Export the workflow JSON into the project repository.

## 3. Verify the deployment
- [ ] `GET /health` returns `{"ok": true}`.
- [ ] Run the smoke test from the README against production with clearly marked test data, then delete that data.
- [ ] Trigger one deliberate failure (e.g. a temporarily invalid credential) and confirm it lands in the dead-letter queue and raises an alert.

## 4. Rollback
- **Cloud Run:** route traffic to the previous revision.
- **VPS:** check out the previous git tag, then restart the service.
- Re-run the smoke test.
