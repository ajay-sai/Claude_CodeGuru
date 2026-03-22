# Versioning & Migration Strategy

*Version: 1.0 | Date: 2026-03-21 | Authors: Data Migration Specialist*

---

## 1. Overview

This document defines how we manage schema evolution, data migrations, and API versioning for the code ingestion system. As we iterate during research and head toward production, we must maintain **backward compatibility** and support **zero-downtime migrations** for data stored across TigerGraph, Qdrant, and PostgreSQL.

**Key principles**:
- **Backward compatibility**: New servers must accept old client requests for at least 2 versions
- **Forward compatibility**: Old servers should reject new requests (safe failure)
- **Zero-downtime migrations**: Schema changes without service interruption
- **Rollback capability**: Every migration must have an inverse
- **Data safety**: No data loss, no corruption, always backup before migration

---

## 2. API Versioning

### 2.1 REST API Versioning

**URL path versioning**: `https://api.example.com/v1/query`

- **Major versions**: Breaking changes (new required fields, removed endpoints)
- **Minor versions**: Backward-compatible additions (new optional fields, new endpoints)
- Version embedded in URL path for clarity and routing simplicity

**Version lifecycle**:
- v1: Initial release
- v2: First major breaking change (e.g., change response format)
- Support policy: Support v(N-1) for 6 months after vN release
- Deprecation warnings: API returns `Warning` header for deprecated endpoints

**Example deprecation response**:
```
HTTP/1.1 200 OK
Warning: 299 - "Endpoint /query will be deprecated in 30 days, use /v2/query instead"

{...}
```

### 2.2 Client Version Negotiation

Clients specify desired version in request header:
```
Accept: application/vnd.codeingest.v1+json
```

Server responds with:
```
Content-Type: application/vnd.codeingest.v1+json
```

If client requests unsupported version, server returns:
```
HTTP/1.1 400 Bad Request
X-Available-Versions: v1, v2
```

**Fallback**: If no version specified, default to latest stable version (v1 for now, but may change to v2 later). Explicit versioning is safer.

---

## 3. Data Model Versioning

Each database has its own versioning scheme:

### 3.1 PostgreSQL Versioning

**Schema migrations**: Use **Alembic** (SQLAlchemy migrations)

```python
# alembic/versions/001_initial.py
def upgrade():
    op.create_table('repositories',
        sa.Column('id', sa.String, primary_key=True),
        sa.Column('url', sa.String, nullable=False),
        ...
    )

def downgrade():
    op.drop_table('repositories')

# alembic/versions/002_add_ingestion_logs.py
def upgrade():
    op.create_table('ingestion_logs',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('repo_id', sa.String, sa.ForeignKey('repositories.id')),
        ...
    )

def downgrade():
    op.drop_table('ingestion_logs')
```

**Migration execution**:
- Auto-run on service startup (if `alembic upgrade head` not yet run)
- Or run manually via CI/CD before deploying new code
- Never run automatically in production without explicit deployment step

**Migration constraints**:
- **Add column**: Always `NULLABLE` or with `DEFAULT`. Avoid renames (add new, copy data, drop old in separate release).
- **Drop column**: Mark as deprecated for 1 release, then drop.
- **Rename column**: Add new column, copy data, switch code, drop old (3-release cycle).
- **Change data type**: Add new column of new type, copy data, switch, drop old.

**Online migration pattern**:
```sql
-- Phase 1: Add new column (nullable)
ALTER TABLE function_summaries ADD COLUMN summary_v2 TEXT;

-- Phase 2: Backfill in batches (non-blocking)
UPDATE function_summaries SET summary_v2 = compute_enhanced_summary(summary) WHERE summary_v2 IS NULL LIMIT 1000;
-- Repeat until all rows done (run as async job)

-- Phase 3: Deploy code that writes to both columns (dual-write)
-- Application code: summary = summary_v2 if not null else summary

-- Phase 4: Deploy code that reads from new column (with fallback)
-- Application code: summary = coalesce(summary_v2, summary)

-- Phase 5: Backfill complete, verify, then drop old column
ALTER TABLE function_summaries DROP COLUMN summary;
```

**Migration tracking table** (record what's been applied):
```sql
CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL,
    revision_id VARCHAR(32),
    PRIMARY KEY (version_num)
);
```

### 3.2 TigerGraph Schema Versioning

TigerGraph uses **GSQL schema** with sequential evolution. No built-in migration versioning; we manage externally.

**Migration scripts directory**:
```
migrations/tigergraph/
├── V1__initial_schema.sql
├── V2__add_critical_flag.sql
├── V3__add_security_edges.sql
└── V4__change_index.sql
```

**Naming convention**: `V{N}__{description}.sql`

**V2 example**:
```sql
-- V2__add_critical_flag.sql
-- Add is_critical flag to Function vertex

ALTER Vertex Function ADD ATTRIBUTE (is_critical BOOLEAN DEFAULT FALSE);

-- Populate based on heuristic
UPDATE Function SET is_critical = TRUE WHERE
    name LIKE '%authenticate%'
    OR name LIKE '%authorize%'
    OR name LIKE '%payment%'
    OR cyclomatic > 20;

-- Add index
CREATE INDEX critical_idx ON Function(is_critical);
```

**Applying migrations**:
```bash
# Manual
gsql -g CodeGraph V2__add_critical_flag.sql

# Automated via script
./scripts/apply_tigergraph_migrations.py --target=all
```

**Script logic**:
1. Query current schema version from metadata table
2. Apply pending migrations in order
3. Record applied version in metadata

**Rollback** (TigerGraph doesn't support DROP ATTRIBUTE easily; plan upgrades as additive first):
- **Add** → **Drop** (in separate release)
- **Change type**: Add new attribute, copy, switch, drop old

### 3.3 Qdrant Schema Versioning

Qdrant collections have config (vector size, distance, hnsw params). To change:
1. Create **new collection** with new config
2. Re-index data into new collection (online, dual-write period)
3. Switch reads to new collection
4. Delete old collection

**Migration script**:
```python
def migrate_qdrant_collection(old_name: str, new_config: Dict):
    client = QdrantClient()

    # 1. Create new collection
    new_name = f"{old_name}_v2"
    client.create_collection(new_name, new_config)

    # 2. Stream all points from old to new
    next_offset = None
    while True:
        records, next_offset = client.scroll(
            collection_name=old_name,
            limit=100,
            offset=next_offset
        )
        points = [
            PointStruct(
                id=r.id,
                vector=r.vector,
                payload=r.payload
            )
            for r in records
        ]
        client.upsert(new_name, points)

        if next_offset is None:
            break

    # 3. Switch alias (atomic operation in Qdrant)
    client.update_collection_alias(
        old_name,
        new_name
    )

    # 4. Delete old collection after validation
    client.delete_collection(old_name)
```

**Zero-downtime**: Use collection aliases. `code_embeddings` is an alias pointing to actual collection. Migration creates `code_embeddings_v2`, backfills, then switches alias atomically.

---

## 4. Data Migration Patterns

### 4.1 Zero-Downtime Migration Checklist

For any schema change requiring data transformation:

- [ ] **Backup**: Full backup of affected tables/collections before migration
- [ ] **Add new**: Add new schema elements (column, attribute, collection) without removing old
- [ ] **Dual-write**: Application writes to both old and new
- [ ] **Backfill**: Async job populates new schema from old
- [ ] **Read-switch**: Application reads from new (with fallback to old if null)
- [ ] **Validate**: Run consistency checks (row counts, checksums, sample queries)
- [ ] **Dual-write off**: Stop writing to old
- [ ] **Old data cleanup**: After sufficient time (1 week), delete old schema elements
- [ ] **Rollback plan**: Documented steps to revert if validation fails

### 4.2 Example Migration: Changing Embedding Dimensions

Scenario: Upgrade from CodeBERT (768d) to Voyage Code (1024d) embeddings.

**Phase 1 - Add new collection**:
```python
# Create new collection with 1024d vectors
client.create_collection(
    "code_embeddings_v2",
    vectors_config=VectorParams(size=1024, distance=Distance.COSINE)
)
```

**Phase 2 - Dual-index**: Ingestion pipeline writes to both collections:
```python
def store_embeddings(nodes, embeddings):
    # Old collection
    qdrant_old.upsert(...)
    # New collection
    qdrant_new.upsert(...)
```

**Phase 3 - Backfill old data**: Process all existing nodes through new embedding model:
```python
for node in get_all_nodes():
    new_emb = voyage_model.encode(node.code)
    qdrant_new.upsert(node.id, new_emb)
```

**Phase 4 - Read-switch**: Query orchestrator uses new collection:
```python
# Initially: try new, fallback to old
results = qdrant_v2.search(...)
if not results:
    results = qdrant_old.search(...)
```

**Phase 5 - After validation (1 week)**: Drop old collection:
```python
client.delete_collection("code_embeddings")
client.update_collection_alias("code_embeddings", "code_embeddings_v2")  # Rename alias
```

---

## 5. Backward Compatibility Guarantees

### 5.1 Compatibility Matrix

| Client Version | Server v1 | Server v2 |
|----------------|-----------|-----------|
| v1             | ✅ OK     | ⚠️ May degrade (missing features) |
| v2             | ❌ Reject (version mismatch) | ✅ OK |

**Policy**: Server accepts any request with version <= current supported range.

**Implementation**:
```python
@app.post("/{version}/query")
async def query_endpoint(version: str, request: QueryRequest):
    if version not in ["v1", "v2"]:
        raise HTTPException(400, f"Unsupported version: {version}")

    if version == "v1":
        # Handle v1 schema even if we're running v2 server
        return handle_v1(request)
    else:
        return handle_v2(request)
```

### 5.2 Deprecation Timeline

1. **Announcement**: Release notes state endpoint deprecation, 90-day timeline
2. **Warning headers**: Server returns `Warning` header for 60 days
3. **Soft deprecation**: For 30 days, endpoint still works but logs warning
4. **Hard deprecation**: Endpoint returns `410 Gone` or `400 Bad Request`
5. **Removal**: Code deleted in next major version

**Example timeline**:
- v1.3: Announce deprecation of `/ingest` synchronous endpoint
- v1.4: Add `Warning` header
- v1.5: Log warnings to error monitoring
- v1.6: Return 410 Gone
- v2.0: Remove code

---

## 6. Rollback Procedures

### 6.1 Database Rollback

**PostgreSQL**:
```bash
# Rollback to previous migration
alembic downgrade -1

# Rollback to specific version
alembic downgrade abc123def456
```

**Preconditions**: Downgrade must be safe (data not lost by dropping columns that contained data you need). Always backup first:
```bash
pg_dump code_ingest > backup_$(date +%Y%m%d).sql
```

**TigerGraph**:
```bash
# Manual: re-run previous schema file
gsql -g CodeGraph V1__initial_schema.sql
```

**Risk**: Older schema may not support newer data format. Best to restore from backup:
```bash
# Restore from backup (Sacrifice data ingested after migration if needed)
pg_restore -d code_ingest backup_20260321.sql
```

### 6.2 Application Rollback

**Kubernetes**:
```bash
# Roll back Helm release
helm rollback code-ingest 1  # to previous revision

# Or pin to specific version
helm upgrade code-ingest ./helm/code-ingest --version=1.2.3
```

**Git-based**:
```bash
# If发现问题，revert PR and redeploy
git revert <commit-sha>
git push origin main
```

---

## 7. Monitoring Migration Health

### 7.1 Migration Metrics

Track during migration:
- **Rows/points migrated per minute**: Should be steady, not slow down due to locks
- **Error rate**: Migration job errors (constraint violations, missing data)
- **Duplicate detection**: Count of nodes already existing (idempotency check)
- **Validation metrics**: Row count old vs new, checksum comparison

### 7.2 Health Checks

Add migration-specific endpoint:
```
GET /admin/migrations/status
```

Response:
```json
{
  "pending_migrations": ["V3__add_security_edges.sql"],
  "last_applied": "V2__add_critical_flag.sql",
  "applied_at": "2025-03-21T12:34:56Z",
  "backfill_progress": {
    "total": 100000,
    "completed": 87432,
    "eta_seconds": 420
  },
  "health": "ok" | "backfill_stalled" | "validation_failed"
}
```

---

## 8. Versioned API Endpoints Lifecycle

| Endpoint | Introduced | Deprecated | Removed | Replacement |
|----------|------------|------------|---------|-------------|
| `/v1/query` | v1.0 | - | - | - |
| `/v1/ingest` (sync) | v1.0 | v1.5 | v1.7 | `/v1/ingest/{job_id}` (async) |
| `/v1/status/:repo_id` | v1.0 | - | - | - |
| `/v2/query` (enhanced) | v1.8 | - | - | - |

**Deprecated endpoint example**:
```python
@app.post("/v1/ingest", deprecated=True)
async def ingest_sync(request: IngestRequest):
    # Still works but logs warning
    logger.warning("Deprecated endpoint /v1/ingest called from " + request.client_host)
    # Redirect to async pattern
    job_id = await start_async_ingestion(request)
    return {"job_id": job_id, "message": "Use /ingest/{job_id} to check status"}
```

---

## 9. Data Integrity Validation

### 9.1 Pre-migration Checks

Run before any migration:
- Record counts: `SELECT COUNT(*) FROM table`
- Checksum sample: `SELECT md5(string_agg(...)) FROM table LIMIT 10000`
- Verify constraints are satisfied (no orphaned records)
- Ensure no active writes (maintenance window or pause ingestion)

### 9.2 Post-migration Checks

After migration:
- Row counts match
- Checksums match
- Spot-check queries return same results
- Application test suite passes

### 9.3 Continuous Validation

**Background job** that runs nightly:
```python
def validate_integrity():
    # Check for orphaned nodes (graph edges to non-existent vertices)
    tigergraph.query("""
        SELECT COUNT(*) FROM Calls c
        WHERE NOT EXISTS (
            SELECT 1 FROM Function f WHERE f.id == c.FROM
        )
    """)

    # Check for missing summaries
    postgres.execute("""
        SELECT COUNT(*) FROM functions f
        LEFT JOIN summaries s ON f.id = s.function_id
        WHERE s.id IS NULL AND f.requires_summary = TRUE
    """)

    # Check embedding dimension consistency
    qdrant_client.get_collection_info()  # Should show expected vector size

    # Send alert if anomalies found
```

---

## 10. Example Migration: Adding New Vertex Type

**Scenario**: Add `Module` vertex to represent directory-level grouping.

**Step 1: Design migration**
```sql
-- V5__add_module_vertex.sql
CREATE VERTEX Module (
    PRIMARY_ID id STRING,
    repo_id STRING,
    path STRING,
    summary STRING,
    INDEX repo_idx INDEX ON (repo_id)
) WITH primary_id_as_attribute = "true";

-- Add edge from File to Module (CONTAIN_IN_MODULE)
CREATE DIRECTED EDGE ContainInModule (
    FROM File TO Module
);
```

**Step 2: Backfill modules from directory structure**
```python
def backfill_modules(repo_id):
    # Get all file paths
    files = postgres.query("""
        SELECT file_path FROM file_summaries WHERE repo_id = %s
    """, repo_id)

    # Group by directory
    modules = {}
    for file_path in files:
        dir_path = os.path.dirname(file_path)
        if dir_path not in modules:
            modules[dir_path] = []
        modules[dir_path].append(file_path)

    # Create Module vertices
    for dir_path, file_list in modules.items():
        module_id = hashlib.md5(f"{repo_id}:{dir_path}".encode()).hexdigest()
        TigergraphClient().upsert_vertex("Module", {
            "id": module_id,
            "repo_id": repo_id,
            "path": dir_path,
            "summary": f"Module containing {len(file_list)} files"
        })

        # Create edges from files to module
        for file_path in file_list:
            file_id = get_file_id(file_path)
            TigergraphClient().upsert_edge("ContainInModule", file_id, module_id)
```

**Step 3: Deploy schema migration first** (no app changes yet)
**Step 4**: Deploy app changes that use `Module` vertices (read-only)
**Step 5**: Verify new functionality works
**Step 6**: (Optional) remove fallback to old code paths

---

## 11. Testing Migrations

### 11.1 Migration Test Fixtures

```python
# tests/migrations/test_v2_add_critical_flag.py
def test_add_critical_flag_migration():
    # Arrange: database at v1
    apply_migration("V1__initial_schema.sql")
    # Insert sample data
    insert_function("func1", critical=False)
    insert_function("auth_handler", critical=False)

    # Act: apply v2 migration
    apply_migration("V2__add_critical_flag.sql")

    # Assert: schema updated
    assert column_exists("function_summaries", "is_critical")

    # Assert: data backfilled correctly
    func_auth = query_function("auth_handler")
    assert func_auth["is_critical"] == True

    func1 = query_function("func1")
    assert func1["is_critical"] == False
```

### 11.2 Rollback Test

```python
def test_migration_rollback_preserves_data():
    # Apply v1 → v2
    apply_migration("V1__initial_schema.sql")
    insert_function("test", critical=False)
    apply_migration("V2__add_critical_flag.sql")
    update_function("test", critical=True)

    # Rollback to v1
    apply_migration("V1__initial_schema.sql")  # or downgrade

    # Data should still exist, is_critical column gone but data intact
    func = query_function("test")
    assert func is not None
    assert "is_critical" not in func  # column removed
```

---

## 12. Emergency Procedures

### 12.1 When Migration Fails Mid-Way

1. **Stop**: Immediately pause any ongoing migration jobs
2. **Assess**: Which components succeeded, which failed?
3. **Partial success**: If schema applied but data incomplete:
   - Option A: Continue backfill from checkpoint
   - Option B: Rollback schema (if safe) and retry later
4. **Full failure**: Restore from backup, investigate root cause, fix migration script, retry

### 12.2 Hotfix Rollback

If new release breaks production:
1. `helm rollback code-ingest 1` (go to previous known-good)
2. Verify health checks pass
3. Investigate logs to identify bug
4. Fix and redeploy

---

## 13. Versioning Release Notes Template

```
## [v1.5.0] - 2025-03-21

### Added
- New `/v2/query` endpoint with improved response format

### Changed
- `/v1/ingest` now returns immediately with job_id (async)
- Query latency optimization for graph queries

### Deprecated
- `/v1/ingest` synchronous mode (use async version)

### Fixed
- Memory leak in embedding generator
- Race condition in Celery workers

### Migration Notes
- No database migration required
- Clients should update to `/v2/query` within 90 days
```

---

## 14. Future: Multi-tenant Schema Versioning

If supporting multiple tenants with different schema versions:

- **Schema per tenant**: Separate database per tenant or schema separation
- **Feature flags**: Tenant-level opt-in to new features
- **Canary deployments**: Roll out new schema to subset of tenants first
- **Migration window**: Schedule per-tenant migrations during low usage

---

**Status**: Ready for implementation after design approval.
