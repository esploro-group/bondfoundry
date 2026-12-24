---
description: Rotating secrets — session secret, OIDC client secret, database creds.
---

# Secret rotation

Where each secret lives, who reads it and how to supply it from a mounted
file (`NAME_FILE`) is in [Secrets](secrets.md). When a secret comes from a
file, rotate it in your secret manager and restart the services that read it.

- **`BONDFOUNDRY_SESSION_SECRET`** — rotate quarterly, or immediately on suspected compromise. Rotating invalidates every active session; users must re-authenticate. Communicate the rotation window in advance.
- **`BONDFOUNDRY_OIDC_CLIENT_SECRET`** — rotate per your IdP's recommended cadence (Entra ID: every 6 months; Okta: per your policy). Update both the IdP and `.env`; restart the agent.
- **`ANTHROPIC_API_KEY`** — rotate per your Anthropic security policy. Coordinate cutover so chat sessions aren't interrupted.
- **Database credentials** — managed via your infra layer. Use Postgres `ALTER USER ... PASSWORD` + update `DATABASE_URL`; restart the engine + agent.
