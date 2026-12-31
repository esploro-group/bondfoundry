---
description: Every BondFoundry secret, which service reads it, and how to supply it from a mounted file.
---

# Secrets

BondFoundry reads each secret from an environment variable `NAME`, or from a
file whose path is in `NAME_FILE`. Use the file form in production. Secret
managers (Vault, AWS Secrets Manager, Azure Key Vault, GCP Secret Manager,
Kubernetes Secrets, Docker secrets) hand secrets to a container as files, and
values in environment variables show up in `docker inspect`, crash dumps and
process listings.

## The secrets

| Secret | Read by | File option | Needed |
|---|---|---|---|
| `DATABASE_URL` | engine REST, governed MCP, workers, migrations (`alembic`), seed, notifications dispatcher | `DATABASE_URL_FILE` | always |
| `BONDFOUNDRY_SESSION_SECRET` | engine REST and agent (session cookies, OIDC state), policy gate (approval envelope signing when `BONDFOUNDRY_ENVELOPE_SECRET` is unset) | `BONDFOUNDRY_SESSION_SECRET_FILE` | always; 32+ characters in `prod` |
| `BONDFOUNDRY_ENVELOPE_SECRET` | policy gate (engine signs, agent verifies approval envelopes) | `BONDFOUNDRY_ENVELOPE_SECRET_FILE` | optional; falls back to the session secret |
| `BONDFOUNDRY_OIDC_CLIENT_SECRET` | engine REST and agent, OIDC sign-in | `BONDFOUNDRY_OIDC_CLIENT_SECRET_FILE` | only with `BONDFOUNDRY_AUTH_BACKEND=oidc` and a confidential client |
| `ANTHROPIC_API_KEY` | agent (passed to the Claude Agent SDK) | `ANTHROPIC_API_KEY_FILE` | for the agent and evals |
| `BONDFOUNDRY_NOTIFICATIONS_KEY` | notifications dispatcher (Fernet key for webhook URLs) | `BONDFOUNDRY_NOTIFICATIONS_KEY_FILE` | when the notifications service runs |

`BONDFOUNDRY_MCP_AUTH_TOKEN` (the shared bearer token for the governed MCP) is
read from the environment only for now.

## How `NAME_FILE` works

The same rules apply to every secret above:

- If `NAME_FILE` is set, the file wins, even when `NAME` is also set. The
  service logs a warning naming both variables (never the value).
- A missing, unreadable, empty or non-UTF-8 file stops the service with an
  error that names the variable and the path. It never falls back to `NAME`
  or to a default.
- A trailing newline (`\n` or `\r\n`) is stripped, so `echo value > file`
  works. Other whitespace is kept.
- An empty `NAME_FILE=` counts as unset.
- `NAME_FILE` is read from the process environment (Compose `env_file`,
  Kubernetes `env`, your shell). A local `.env` file that only the engine's
  settings loader reads is not consulted for `NAME_FILE`.

The images run as uid 1000 (not root), so the file must be readable by that
user.

## Redaction

Engine and agent settings hold secrets as `pydantic.SecretStr`. They show as
`**********` in `repr`, logs and `model_dump`, including the engine's startup
log line.

## Production checks

With `BONDFOUNDRY_ENV=prod` the engine refuses to start when:

- `DATABASE_URL` is the built-in local default, or any URL whose password is
  the stock `postgres`. Give the database user its own password.
- `BONDFOUNDRY_SESSION_SECRET` is unset or shorter than 32 characters.

## Kubernetes

`kubectl apply -k deploy/kubernetes/base/` does not create a Secret. Create
`bondfoundry-secrets` yourself, then apply the base:

- **Secret manager**: `deploy/kubernetes/examples/secrets/external-secret.yaml`
  is an External Secrets Operator `ExternalSecret` that builds
  `bondfoundry-secrets` from Vault or a cloud secret manager.
- **Local cluster**: `deploy/kubernetes/examples/secrets/local/` is a
  `secretGenerator` that builds the Secret from files you write into its
  git-ignored `secrets/` folder. It fails if a file is missing.

The API, worker and migration manifests mount `bondfoundry-secrets` read-only
at `/run/secrets/bondfoundry` with mode `0440` and `fsGroup: 1000`, and set
`DATABASE_URL_FILE` and `BONDFOUNDRY_SESSION_SECRET_FILE` to the files there.
For any other key you add to the Secret, add a matching `NAME_FILE` entry,
for example:

```yaml
env:
  - name: BONDFOUNDRY_OIDC_CLIENT_SECRET_FILE
    value: /run/secrets/bondfoundry/BONDFOUNDRY_OIDC_CLIENT_SECRET
```

## Docker Compose

The bundled `docker-compose.yml` is for local use and passes secrets through
`.env`. To use files instead, add Compose secrets in an override file:

```yaml
# docker-compose.override.yml
services:
  engine-rest:
    environment:
      BONDFOUNDRY_SESSION_SECRET_FILE: /run/secrets/bondfoundry_session_secret
    secrets:
      - bondfoundry_session_secret
secrets:
  bondfoundry_session_secret:
    file: ./secrets/bondfoundry_session_secret
```

Compose mounts a file secret with the host file's owner and mode, and the
containers run as uid 1000, so make the host file readable by that user
(for example `chmod 0440` with group id 1000). Keep the `secrets/` folder out
of git.

## Rotation

See [Secret rotation](secret-rotation.md). With file-based secrets, update the
value in your secret manager, let it refresh the file, and restart the
services. Settings such as `DATABASE_URL` are loaded once at start-up, so a
restart is what makes every component use the new value.
