# Deployment Runbook

This runbook documents procedures for deploying BondFoundry to production environments.

## Prerequisites

Before deployment:
1. Docker images built and pushed to container registry
2. Database credentials and secrets configured
3. TLS certificates obtained (for HTTPS)
4. DNS records configured (if applicable)

## Environment Variables

### Required for Production

| Variable | Description | Example |
|----------|-------------|---------|
| `ENVIRONMENT` | Environment name | `production` |
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+asyncpg://user:pass@host:5432/db` |
| `REDIS_URL` | Redis connection string | `redis://localhost:6379` |
| `SECRET_KEY` | Application secret (min 32 chars) | `openssl rand -hex 32` |
| `API_KEYS` | Comma-separated API keys | `key1,key2,key3` |
| `CORS_ORIGINS` | Allowed CORS origins | `https://app.example.com` |

### Optional Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `LOG_LEVEL` | `WARNING` | Logging verbosity |
| `LOG_JSON` | `true` | JSON-formatted logs |
| `RATE_LIMIT_RPM` | `100` | Requests per minute limit |
| `DISABLE_DOCS_IN_PRODUCTION` | `true` | Hide OpenAPI docs |
| `MAX_UPLOAD_SIZE_MB` | `10` | Max file upload size |
| `MAX_CSV_ROWS` | `10000` | Max CSV rows per upload |

## Docker Compose Deployment

### Initial Setup

```bash
# Clone repository
git clone https://github.com/esploro-group/bondfoundry.git
cd bondfoundry

# Create production environment file
cp .env.example .env.production

# Edit with production values
vim .env.production
```

### Configure Environment

```bash
# .env.production
ENVIRONMENT=production
DATABASE_URL=postgresql+asyncpg://bondfoundry:secure-password@postgres:5432/bondfoundry
REDIS_URL=redis://redis:6379
SECRET_KEY=your-32-character-secret-key-here
API_KEYS=production-api-key-1,production-api-key-2
CORS_ORIGINS=https://app.yourdomain.com
AUTH_ENABLED=true
RATE_LIMIT_ENABLED=true
LOG_LEVEL=WARNING
LOG_JSON=true
```

### TLS Certificates

Place TLS certificates in `./certs/`:

```bash
mkdir -p certs
# Copy your certificates
cp /path/to/fullchain.pem certs/
cp /path/to/privkey.pem certs/
```

### Deploy

```bash
# Build images
docker compose -f docker-compose.prod.yml build

# Run database migrations
docker compose -f docker-compose.prod.yml --profile migration run migrate

# Start services
docker compose -f docker-compose.prod.yml up -d

# Check status
docker compose -f docker-compose.prod.yml ps

# View logs
docker compose -f docker-compose.prod.yml logs -f api
```

### Scaling

```bash
# Scale API replicas
docker compose -f docker-compose.prod.yml up -d --scale api=4

# Scale workers
docker compose -f docker-compose.prod.yml up -d --scale worker=4
```

### Updates

```bash
# Pull latest images
docker compose -f docker-compose.prod.yml pull

# Run migrations
docker compose -f docker-compose.prod.yml --profile migration run migrate

# Rolling restart
docker compose -f docker-compose.prod.yml up -d --no-deps api
docker compose -f docker-compose.prod.yml up -d --no-deps worker
```

## Kubernetes Deployment

### Prerequisites

- `kubectl` configured with cluster access
- Container registry access configured
- Secrets created in cluster

### Create Namespace

```bash
kubectl apply -f deploy/kubernetes/base/namespace.yaml
```

### Configure Secrets

```bash
# Create secrets from environment variables
kubectl create secret generic bondfoundry-secrets \
  --namespace bondfoundry \
  --from-literal=DATABASE_URL='postgresql+asyncpg://user:pass@host:5432/db' \
  --from-literal=REDIS_URL='redis://redis:6379' \
  --from-literal=SECRET_KEY='your-secret-key' \
  --from-literal=API_KEYS='key1,key2'
```

Or use External Secrets Operator for AWS Secrets Manager integration (see `deploy/kubernetes/examples/secrets/external-secret.yaml`). The base manifests do not create this Secret; they mount it as files and read each key through `<NAME>_FILE` (see `documentation/operations/secrets.md`).

### Deploy to Staging

```bash
# Apply staging configuration
kubectl apply -k deploy/kubernetes/overlays/staging

# Check deployment status
kubectl get pods -n bondfoundry-staging

# View logs
kubectl logs -n bondfoundry-staging -l app=bondfoundry -f
```

### Deploy to Production

```bash
# Run database migrations first
kubectl apply -f deploy/kubernetes/base/migration-job.yaml
kubectl wait --for=condition=complete job/bondfoundry-migration -n bondfoundry

# Apply production configuration
kubectl apply -k deploy/kubernetes/overlays/production

# Check deployment status
kubectl get pods -n bondfoundry

# Verify HPA
kubectl get hpa -n bondfoundry
```

### Rolling Updates

```bash
# Update image tag
kubectl set image deployment/bondfoundry-api \
  api=bondfoundry:v1.2.0 \
  -n bondfoundry

# Watch rollout
kubectl rollout status deployment/bondfoundry-api -n bondfoundry
```

### Rollback

```bash
# View rollout history
kubectl rollout history deployment/bondfoundry-api -n bondfoundry

# Rollback to previous version
kubectl rollout undo deployment/bondfoundry-api -n bondfoundry

# Rollback to specific revision
kubectl rollout undo deployment/bondfoundry-api --to-revision=2 -n bondfoundry
```

## Health Checks

### Verify API Health

```bash
# Docker Compose
curl http://localhost/health

# Kubernetes
kubectl port-forward svc/bondfoundry-api 8000:8000 -n bondfoundry
curl http://localhost:8000/health
```

Expected response:
```json
{
  "status": "healthy",
  "version": "0.1.0",
  "database": "connected",
  "redis": "connected"
}
```

### Verify Metrics

```bash
curl http://localhost/metrics
```

## Troubleshooting

### API Not Starting

1. Check logs for configuration validation errors:
   ```bash
   docker compose -f docker-compose.prod.yml logs api
   ```

2. Common issues:
   - `SECRET_KEY must be changed from default` - Set a proper secret key
   - `CORS_ORIGINS cannot be '*'` - Specify explicit origins
   - `AUTH_ENABLED must be true` - Enable authentication
   - `API_KEYS must be configured` - Set API keys

### Database Connection Failed

1. Verify database is accessible:
   ```bash
   docker compose -f docker-compose.prod.yml exec postgres pg_isready
   ```

2. Check connection string format and credentials

### Rate Limiting Issues

1. Check rate limit configuration:
   - `RATE_LIMIT_RPM` - Requests per minute (default: 100)

2. Rate limit headers in response:
   - `X-RateLimit-Limit` - Max requests
   - `X-RateLimit-Remaining` - Remaining in window

### Worker Not Processing Jobs

1. Check Redis connectivity:
   ```bash
   docker compose -f docker-compose.prod.yml exec redis redis-cli ping
   ```

2. Check worker logs:
   ```bash
   docker compose -f docker-compose.prod.yml logs worker
   ```

3. Verify Dramatiq is running:
   ```bash
   docker compose -f docker-compose.prod.yml exec worker pgrep -f dramatiq
   ```

## Monitoring

### Prometheus Metrics

BondFoundry exposes metrics at `/metrics`:

| Metric | Description |
|--------|-------------|
| `http_requests_total` | Total HTTP requests by method, path, status |
| `http_request_duration_seconds` | Request duration histogram |
| `db_queries_total` | Database queries by operation |
| `pricing_calculations_total` | Bond pricing calculations |
| `eod_valuations_total` | EOD valuation runs |

### Grafana Dashboard

Import the dashboard from `examples/grafana/bondfoundry-dashboard.json` (if available).

### Alerting

Recommended alerts:
- API error rate > 5%
- Request latency p99 > 5s
- Worker queue depth > 1000
- Database connection failures

## Backup & Recovery

### Database Backup

```bash
# Docker Compose
docker compose -f docker-compose.prod.yml exec postgres \
  pg_dump -U postgres bondfoundry > backup.sql

# Kubernetes
kubectl exec -n bondfoundry deploy/postgres -- \
  pg_dump -U postgres bondfoundry > backup.sql
```

### Database Restore

```bash
# Docker Compose
docker compose -f docker-compose.prod.yml exec -T postgres \
  psql -U postgres bondfoundry < backup.sql
```

## Security Checklist

Before going live, verify:

- [ ] `SECRET_KEY` is unique and secure (32+ characters)
- [ ] `CORS_ORIGINS` lists only allowed domains
- [ ] `AUTH_ENABLED=true` is set
- [ ] `API_KEYS` are configured and distributed securely
- [ ] TLS certificates are valid and properly configured
- [ ] Database credentials are rotated from defaults
- [ ] Network policies restrict pod communication (Kubernetes)
- [ ] `/docs` and `/redoc` are disabled (`DISABLE_DOCS_IN_PRODUCTION=true`)
- [ ] Log level is appropriate (`WARNING` or `ERROR`)
- [ ] Rate limiting is enabled and configured
