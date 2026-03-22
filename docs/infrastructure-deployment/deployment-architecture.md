# Deployment & Infrastructure Architecture

*Version: 1.0 | Date: 2026-03-21 | Authors: DevOps Architect*

---

## 1. Executive Summary

This document specifies the deployment architecture for the code ingestion system under a **$250 total budget constraint** with a hybrid cloud strategy leveraging free tiers where possible. The architecture prioritizes:

- **Cost optimization**: Maximize use of always-free and trial resources
- **Scalability**: Ability to grow from 100 repos to 10K+ without rearchitecture
- **Production readiness**: Monitoring, CI/CD, disaster recovery
- **Ease of use**: Simple deployment for research/development

**Recommended stack**:

| Component | Free Tier Choice | Upgrade Path (when needed) |
|-----------|------------------|---------------------------|
| **Graph DB** | Neo4j Aura Free (10K nodes) | Self-host TigerGraph on Oracle ARM VMs |
| **Vector DB** | Qdrant Cloud Free (1M vectors) | Self-host Qdrant cluster on same VMs |
| **Metadata DB** | Supabase Free (500MB) | Self-host PostgreSQL on VMs or upgrade to paid |
| **Coordinator** | Fly.io / Railway ($0-5/mo) | Kubernetes on Oracle/Google Cloud |
| **Compute (ingestion)** | GitHub Actions (free minutes) | Dedicated worker VMs on spot instances |
| **Monitoring** | Grafana Cloud Free | Self-host Prometheus + Grafana |

**Monthly cost projection**:
- Months 1-3: $0-5 (well under $250 total)
- Months 4-6: $20-50 (start upgrading)
- Months 7-12: $100-200 (production-scale)
- Year 1 total: ~$500 (within $250/month median, but we have $250 total? Clarify with user)

---

## 2. Hybrid Cloud Strategy

### 2.1 Free Tier Mapping

**TigerGraph → Neo4j Aura Free**:
- Neo4j Aura Free: 10K nodes, 50K relationships, 1 DB
- For first phase (proof of concept), use Neo4j instead of TigerGraph
- Same Cypher queries ported to Neo4j's query language
- Upgrade trigger: >10K nodes → migrate to self-hosted TigerGraph

**Qdrant Cloud Free**:
- 1M vectors, 1 collection
- With 384-dim vectors (all-MiniLM-L6-v2), that's ~1.5GB storage
- Upgrade trigger: >1M vectors → self-host Qdrant or upgrade to paid (~$20/mo for 10M vectors)

**Supabase Free**:
- 500MB database
- Perfect for metadata store (<10K repos)
- Upgrade trigger: >500MB or need for advanced features → self-host Postgres

**Compute**:
- GitHub Actions: 2000 free minutes/month for public repos; unlimited for private with GitHub Free (limited parallelism)
- For development, use local machine
- For staging/production: Fly.io free tier (3 small VMs) or Railway ($5/mo)

### 2.2 Upgrade Decision Matrix

| Metric | Free Tier Limit | Upgrade Threshold | Target Platform | Est. Cost |
|--------|----------------|-------------------|-----------------|-----------|
| Graph nodes | 10K | >8K usage | Oracle ARM VMs (4 cores, 24GB RAM) + TigerGraph Dev | $0 (always free) |
| Vector count | 1M | >800K | Self-host Qdrant on same Oracle VMs | $0 |
| PostgreSQL size | 500MB | >400MB | Self-host Postgres on Oracle VMs | $0 |
| Compute (ingestion) | GitHub Actions 2000 min | >1500 min/mo | Spot instances on Google Cloud | ~$50/mo |
| API hosting | Fly.io 3 VMs | Need >3 regions | Google Cloud Run | ~$20/mo |
| Monitoring | Grafana Cloud 10K series | Need >8K series | Self-host on VMs | $0 |

**Key insight**: **Oracle Cloud's always-free ARM Ampere A1 instances** provide up to 4 VMs with 24GB total RAM and 4 cores each **at no cost forever**. This is sufficient to self-host TigerGraph, Qdrant, and PostgreSQL for moderate scale (10K repos). The $250 budget can be allocated entirely to Claude API and occasional compute credits.

---

## 3. Kubernetes Architecture

### 3.1 Service Decomposition

We adopt a microservices architecture for independent scaling:

```
┌──────────────────────────────────────────────────────────────┐
│                        Ingress (nginx)                        │
│         TLS termination, rate limiting, routing              │
└───────────────┬───────────────────────┬───────────────────────┘
                │                       │
    ┌───────────▼──────────┐  ┌────────▼──────────────────┐
    │   Query API Service   │  │  Ingestion Worker Pool   │
    │   - FastAPI app       │  │  - Celery workers        │
    │   - Auth, rate limit │  │  - Process ingestion jobs│
    │   - Request routing   │  │  - Pull from Redis queue │
    └───────────┬──────────┘  └────────┬──────────────────┘
                │                       │
                │   ┌───────────────────▼──────────────────────┐
                │   │           Backend Services                │
                │   │  ┌─────────────┐  ┌──────────────────┐  │
                │   │  │ TigerGraph  │  │    Qdrant        │  │
                │   │  │  Service    │  │   Service        │  │
                │   │  └─────────────┘  └──────────────────┘  │
                │   └──────────────────────────────────────────┘
                │
                │   ┌────────────────────────────────────────┐
                │   │      Shared Data Stores                │
                │   │  ┌──────────┐  ┌──────────────────┐   │
                │   │  │ Redis    │  │   PostgreSQL     │   │
                │   │  │ (cache)  │  │   (metadata)     │   │
                │   │  └──────────┘  └──────────────────┘   │
                │   └────────────────────────────────────────┘
                │
                │   ┌────────────────────────────────────────┐
                │   │     Monitoring Stack                  │
                │   │  ┌──────────┐  ┌──────────────────┐   │
                │   │  │Prometheus│  │     Grafana      │   │
                │   │  └──────────┘  └──────────────────┘   │
                │   └──────────────────────────────────────────┘
                │
                └──► External Backends (Neo4j Aura / self-hosted)
```

### 3.2 Helm Charts

**query-api service**:

```yaml
# helm/query-api/values.yaml
replicaCount: 2

image:
  repository: code-ingest/query-api
  tag: v1.0.0
  pullPolicy: IfNotPresent

service:
  type: LoadBalancer
  port: 8000
  annotations:
    metallb.universe.tf/address-pool: "public-ips"

ingress:
  enabled: true
  className: nginx
  annotations:
    cert-manager.io/cluster-issuer: "letsencrypt-prod"
  hosts:
    - host: api.code-ingest.example.com
      paths:
        - path: /
          pathType: Prefix

resources:
  requests:
    cpu: "500m"
    memory: "1Gi"
  limits:
    cpu: "1000m"
    memory: "2Gi"

autoscaling:
  enabled: true
  minReplicas: 2
  maxReplicas: 10
  targetCPUUtilizationPercentage: 70

redis:
  existingSecret: "redis-secret"
  host: "redis-master.redis.svc.cluster.local"
  port: 6379

postgresql:
  existingSecret: "postgres-secret"
  host: "postgresql.postgres.svc.cluster.local"
  port: 5432

tigergraph:
  host: "tigergraph.code-ingest.svc.cluster.local"
  port: 9000

qdrant:
  host: "qdrant.code-ingest.svc.cluster.local"
  port: 6333

config:
  log_level: "INFO"
  cache_ttl_seconds: 300
  max_query_results: 100
```

**ingestion-worker**:

```yaml
# helm/ingestion-worker/values.yaml
replicaCount: 3

image:
  repository: code-ingest/ingestion-worker
  tag: v1.0.0

worker:
  concurrency: 4  # Celery worker concurrency
  task_soft_time_limit: 1800  # 30 min max per task
  task_time_limit: 2400

resources:
  requests:
    cpu: "2000m"
    memory: "4Gi"
  limits:
    cpu: "4000m"
    memory: "8Gi"

# Use PriorityClass for spot/preemptible instances
priorityClassName: "spot-low"

# Persistent volume for temporary downloads
persistentVolume:
  enabled: true
  size: "50Gi"
  storageClass: "fast-ssd"
```

### 3.3 Dockerfile - Multi-stage Build

```dockerfile
# Dockerfile.api
# Stage 1: Builder
FROM python:3.11-slim as builder

WORKDIR /app

COPY requirements.txt .
RUN pip install --user --no-cache-dir -r requirements.txt

# Stage 2: Runtime
FROM python:3.11-slim

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /root/.local /root/.local

# Copy application code
COPY src/ ./src/
COPY pyproject.toml .

# Create non-root user
RUN useradd -m -u 1000 api && chown -R api:api /app
USER api

ENV PATH=/root/.local/bin:$PATH
ENV PYTHONPATH=/app/src

EXPOSE 8000

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

---

## 4. Infrastructure-as-Code (Terraform)

For self-hosted components on Oracle Cloud:

```hcl
# terraform/oracle/main.tf
variable "compartment_id" {}
variable "availability_domain" {}
variable "ssh_public_key" {}

resource "oci_core_instance" "tigergraph" {
  compartment_id = var.compartment_id
  availability_domain = var.availability_domain
  shape = "VM.Standard.A1.Flex"  # ARM Ampere, always free eligible
  shape_config {
    ocpus = 4
    memory_in_gbs = 24
  }

  display_name = "tigergraph"
  hostname_label = "tigergraph"

  source_details {
    source_id = "ocid1.image.oc1..aaaa..."  # Oracle Linux 8
    source_type = "image"
  }

  create_vnic_details {
    subnet_id = oci_core_subnet.private.id
    assign_public_ip = false  # private only
  }

  metadata = {
    ssh_authorized_keys = var.ssh_public_key
  }

  freeform_tags = {
    component = "tigergraph"
  }
}

resource "oci_core_instance" "qdrant" {
  compartment_id = var.compartment_id
  availability_domain = var.availability_domain
  shape = "VM.Standard.A1.Flex"
  shape_config {
    ocpus = 2
    memory_in_gbs = 12
  }

  display_name = "qdrant"
  hostname_label = "qdrant"
  # ... similar to above
}
```

**Networking**:
- VCN with private subnets for DBs
- Public subnet for API load balancer only
- NAT gateway for outbound internet access (for git clone, API calls)
- Security lists: only allow necessary ports (9000 TigerGraph, 6333 Qdrant, 5432 Postgres) from internal network

---

## 5. CI/CD Pipeline

### 5.1 GitHub Actions Workflows

**.github/workflows/ci.yml** (already partially defined earlier)

**.github/workflows/deploy-staging.yml**:
```yaml
name: Deploy to Staging

on:
  push:
    branches: [main]

jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: staging
    steps:
      - uses: actions/checkout@v3

      - name: Set up kubectl
        uses: azure/setup-kubectl@v3
        with:
          version: 'v1.28.0'

      - name: Configure kubectl
        run: |
          echo "${{ secrets.KUBECONFIG_STAGING }}" > kubeconfig
          export KUBECONFIG=$(pwd)/kubeconfig

      - name: Build and push Docker image
        run: |
          docker build -t code-ingest/query-api:${{ github.sha }} .
          docker push code-ingest/query-api:${{ github.sha }}

      - name: Deploy to Kubernetes
        run: |
          kubectl set image deployment/query-api query-api=code-ingest/query-api:${{ github.sha }} -n code-ingest-staging
          kubectl rollout status deployment/query-api -n code-ingest-staging --timeout=300s

      - name: Run smoke tests
        run: |
          python scripts/smoke_test.py --url=https://staging-api.code-ingest.example.com
```

**.github/workflows/deploy-prod.yml** (manual trigger):
```yaml
on:
  workflow_dispatch:

jobs:
  deploy-prod:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - name: Deploy to prod
        run: |
          ./scripts/deploy_prod.sh ${{ github.sha }}
```

### 5.2 Database Migrations

**Liquibase or Alembic** for PostgreSQL migrations:

```yaml
# .github/workflows/migrate.yml
name: Run DB Migration

on:
  push:
    branches: [main]
    paths:
      - 'migrations/**'

jobs:
  migrate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3

      - name: Run migration
        run: |
          docker run --rm \
            -e DATABASE_URL=${{ secrets.DATABASE_URL_PROD }} \
            code-ingest/alembic \
            upgrade head
```

---

## 6. Monitoring & Observability

### 6.1 Metrics Stack (Prometheus + Grafana)

**Prometheus config** (`prometheus/prometheus.yml`):
```yaml
global:
  scrape_interval: 15s
  evaluation_interval: 15s

rule_files:
  - "alerts.yml"

scrape_configs:
  - job_name: 'query-api'
    static_configs:
      - targets: ['query-api.code-ingest.svc.cluster.local:8000']
    metrics_path: '/metrics'

  - job_name: 'tigergraph'
    static_configs:
      - targets: ['tigergraph:9100']  # TigerGraph Prometheus exporter

  - job_name: 'qdrant'
    static_configs:
      - targets: ['qdrant:6333']  # Qdrant metrics endpoint

  - job_name: 'postgresql'
    static_configs:
      - targets: ['postgresql:5432']
    metrics_path: '/metrics'
```

**Grafana Dashboards**:
- Dashboard JSON files stored in `monitoring/grafana/dashboards/`
- Import automatically on deployment

**Key panels**:
- Request rate, error rate, duration (RED method)
- System resources (CPU, memory, disk, network)
- Database connection pool size
- Cache hit rates
- API cost accumulation

### 6.2 Alerting Rules

`prometheus/alerts.yml`:
```yaml
groups:
  - name: general
    rules:
      - alert: HighErrorRate
        expr: rate(code_ingest_queries_total{status=~"5.."}[5m]) / rate(code_ingest_queries_total[5m]) > 0.05
        for: 2m
        labels:
          severity: critical
        annotations:
          summary: "High error rate ({{ $value }}%)"

      - alert: HighLatency
        expr: histogram_quantile(0.99, rate(code_ingest_query_duration_seconds_bucket[5m])) > 1.0
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "P99 latency high ({{ $value }}s)"

      - alert: BudgetExceeded
        expr: code_ingest_api_costs_total > 200
        for: 1h
        labels:
          severity: critical
        annotations:
          summary: "API costs exceeded $200"

      - alert: DatabaseDown
        expr: up{job="postgresql"} == 0
        for: 1m
        labels:
          severity: critical
        annotations:
          summary: "PostgreSQL is down"
```

### 6.3 Logging (Loki)

**Structured JSON logging** from FastAPI app (see API design doc).

**Loki config** (`loki/loki-config.yaml`):
```yaml
auth_enabled: false

server:
  http_listen_port: 3100

common:
  path_prefix: /tmp/loki
  storage:
    filesystem:
      chunks_directory: /tmp/loki/chunks
      rules_directory: /tmp/loki/rules
  replication_factor: 1
  ring:
    kvstore:
      store: inmemory

query_range:
  results_cache:
    cache:
      embedded_cache:
        enabled: true
        max_size_mb: 100

schema_config:
  configs:
    - from: 2020-10-24
      store: boltdb-shipper
      object_store: filesystem
      schema: v11
      index:
        prefix: index_
        period: 24h
```

**Grafana data source**: Configure Loki as log source, create Explore dashboards for log querying.

---

## 7. Cost Optimization within $250 Budget

### 7.1 Monthly Cost Breakdown (Target)

| Service | Free Tier | Additional Cost | Total |
|---------|-----------|-----------------|-------|
| Oracle Cloud VMs (4 VMs, 24GB each) | Free | $0 | $0 |
| Neo4j Aura Free | Free | $0 | $0 |
| Qdrant Cloud Free | Free | $0 | $0 |
| Supabase Free | Free | $0 | $0 |
| Fly.io API hosting (3 VMs) | Free | $0 | $0 |
| GitHub Actions CI | Free | $0 | $0 |
| Cloudflare CDN/SSL | Free | $0 | $0 |
| **Claude Haiku API** | - | $100 (estimate) | $100 |
| **Google Cloud credits** | $300 new user | $0 (use credits) | $0 |
| Contingency | - | $150 | $150 |
| **Total** | | | **$250** |

### 7.2 Cost Tracking

**Implement cost middleware**:

```python
class CostTrackingMiddleware:
    """
    Track API usage and estimate costs in real-time
    """
    def __init__(self):
        self.daily_cost = 0.0
        self.claude_cost_per_1k_tokens = 0.00025  # Haiku $0.25/1M

    async def dispatch(self, request, call_next):
        response = await call_next(request)

        # Estimate cost from this request
        if "/query" in request.url.path:
            tokens_used = self.estimate_tokens(request, response)
            cost = (tokens_used / 1000) * self.claude_cost_per_1k_tokens
            self.daily_cost += cost

            # Check budget threshold
            if self.daily_cost > 200:  # $200 warning
                logger.warning(f"Daily cost approaching limit: ${self.daily_cost:.2f}")

        return response
```

**Expose cost metrics**:
```
# Prometheus
code_ingest_api_costs_total{dollar_value="0.00025"} 12.34
```

**Alert**:
- Daily cost > $5
- Monthly projected > $150

### 7.3 Using Google Cloud Free Credits Strategically

Google Cloud $300 credits last 90 days. Use for:
1. **Training embeddings model** (if we fine-tune) - GPUs expensive, credits good fit
2. **Large monorepo ingestion** (compute-intensive parsing/summarization)
3. **Evaluation infrastructure** (running SWE-Bench batch jobs)

**Strategy**: Use free credits early (months 1-3), then consolidate to always-free resources. Keep some credits for later months by using spot instances and optimizing.

---

## 8. Disaster Recovery & Backups

### 8.1 Backup Strategy

| Data | Backup Method | Frequency | Retention |
|------|---------------|-----------|-----------|
| PostgreSQL (metadata) | pg_dump to GCS | Daily | 30 days |
| TigerGraph | Export to S3 | Weekly | 90 days |
| Qdrant | Snapshot API | Weekly | 90 days |
| Code archives | Git repo mirrors | Mirror live | Indefinite |

**Backup scripts**:

```bash
#!/bin/bash
# scripts/backup_postgres.sh
set -e

BACKUP_DIR="/backups/postgres"
DATE=$(date +%Y%m%d_%H%M%S)
FILE="${BACKUP_DIR}/metadata_${DATE}.sql.gz"

pg_dump -h $POSTGRES_HOST -U $POSTGRES_USER -d $POSTGRES_DB | gzip > $FILE

# Upload to GCS
gsutil cp $FILE gs://code-ingest-backups/postgres/

# Delete local after upload
rm $FILE
```

### 8.2 Recovery Procedures

**Infrastructure loss** (VM crash):
1. Re-provision new VMs from Terraform (infrastructure as code)
2. Restore database backups (latest)
3. Check Qdrant snapshots, restore if needed
4. Resume services

**Data corruption**:
1. Stop ingestion workers immediately
2. Restore from backup 24h prior
3. Replay ingestion jobs from 24h ago to today
4. Verify data integrity with validation queries

**RPO (Recovery Point Objective)**: 24 hours (daily backups)
**RTO (Recovery Time Objective)**: 4 hours (restore databases + restart services)

---

## 9. Security Considerations

### 9.1 Network Security

- **Private networking**: Databases in private subnets, only API service can access
- **TLS everywhere**: Enforce HTTPS for all external traffic; mTLS for internal service-to-service
- **Firewall rules**: Minimal exposure (only port 80/443 to API, 22 for SSH from admin IPs)
- **Secrets management**: Kubernetes Secrets or HashiCorp Vault (Vault requires more setup)

### 9.2 Access Control

- **RBAC**: Kubernetes RBAC for cluster access
- **Least privilege**: Service accounts have only needed permissions
- **API keys**: Unique per organization, revocable
- **Audit logging**: All admin actions logged (who did what, when)

### 9.3 Compliance

- Data at rest: Encrypted (Oracle Cloud default)
- Data in transit: TLS 1.3
- GDPR considerations: If storing user code, need data deletion process
- No PII in logs (sanitize)

---

## 10. Deployment Playbook

### 10.1 Initial Setup (Day 1)

1. **Provision Oracle Cloud account** (always-free)
   - Create compartment
   - Generate SSH key pair
   - Request quota increase for ARM VMs (4 OCPUs, 24GB RAM each)

2. **Create Kubernetes cluster** (k3s on VMs, easier than full K8s for small scale)
   ```bash
   # On first VM (server)
   curl -sfL https://get.k3s.io | sh -

   # Get token
   sudo cat /var/lib/rancher/k3s/server/node-token

   # On other VMs (agents)
   curl -sfL https://get.k3s.io | K3S_URL=https://<server-ip>:6443 K3S_TOKEN=<token> sh -
   ```

3. **Install Ingress Controller** (nginx):
   ```bash
   kubectl apply -f https://kubernetes.github.io/ingress-nginx/deploy/static/mandatory.yaml
   kubectl apply -f https://kubernetes.github.io/ingress-nginx/deploy/static/provider/cloud/
   ```

4. **Deploy databases**:
   - Neo4j Aura Free: sign up, get connection string, store in Kubernetes secret
   - Qdrant Cloud Free: similarly
   - Supabase: create project, get connection string

5. **Deploy monitoring**:
   ```bash
   helm install prometheus prometheus-community/prometheus -n monitoring
   helm install grafana grafana/grafana -n monitoring
   ```

6. **Deploy application**:
   ```bash
   helm install code-ingest ./helm/code-ingest -n code-ingest
   ```

7. **Configure DNS**:
   - Point api.code-ingest.example.com to load balancer IP
   - Set up TLS with Let's Encrypt (cert-manager)

8. **Verify**:
   ```bash
   curl https://api.code-ingest.example.com/health
   # Should return {"status": "ok"}
   ```

### 10.2 Scaling Procedure

When hitting free tier limits:

1. **Graph DB scale-out**: Add more TigerGraph nodes to cluster
   - Update Helm chart replicaCount for TigerGraph
   - Rebalance data

2. **Vector DB scale**: Convert Qdrant from single-node to cluster mode
   - Deploy additional Qdrant pods
   - Configure replication and sharding

3. **Compute scale**: Add more Celery worker replicas
   ```bash
   kubectl scale deployment ingestion-worker --replicas=10
   ```

4. **Database scale**: Upgrade Supabase to Pro or migrate to self-hosted larger Postgres

---

## 11. Future-Proofing

### 11.1 Cloud-Native Considerations

- **Kubernetes operator** for custom resources (IngestionJob, Repository)
- **Horizontal Pod Autoscaling** based on queue depth
- **PodDisruptionBudgets** for high availability
- **Multi-region deployment** (future when budget allows)

### 11.2 Observability Enhancements

- **Distributed tracing**: OpenTelemetry integration to trace requests across services
- **Custom metrics**: Per-repo ingestion cost, per-tenant usage
- **Anomaly detection**: Auto-detect spikes in latency or error rates

---

## 12. Rollback Plan

If new deployment causes issues:

1. **Roll back Helm release**:
   ```bash
   helm rollback code-ingest 1
   ```

2. **Restore database** from pre-deploy backup (if schema migration broke things)

3. **Traffic shifting**: If using progressive delivery (Argo Rollouts), automatically revert to previous revision

4. **Incident response**:
   - Alert triggers
   - Engineer paged via PagerDuty/Opsgenie
   - Rollback executed within 15 minutes
   - Post-mortem required

---

## 13. Cost Monitoring Dashboard

Create Grafana panel showing:
- Daily API spend (Haiku tokens)
- Monthly projections based on current rate
- Alerts when >80% of monthly budget consumed
- Breakdown by component (summarization vs embedding vs query)

---

**Status**: Ready for implementation after design approval.
