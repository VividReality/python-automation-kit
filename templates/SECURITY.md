# Security Notes: {{PROJECT_NAME}}

- **Secrets:** come only from environment variables or a secret manager. Never stored in code or in the repo; `.env` is git-ignored.
- **Inbound webhooks:** HMAC-SHA256 signatures, checked in constant time. Body size is capped at 1 MB.
- **Least privilege:** API tokens are scoped to the minimum needed (e.g. HubSpot contacts read/write only).
- **Logs:** email, phone, token and password fields are redacted automatically.
- **Personal data:** collect only the fields the service needs. Document retention, and how to delete a person's data on request.
- **Dependencies:** standard-library Python only, so there are no third-party packages to patch.
