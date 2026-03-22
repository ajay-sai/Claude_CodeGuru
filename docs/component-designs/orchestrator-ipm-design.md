# Query Orchestrator & Ingestion Policy Model (IPM) Design

*Version: 1.0 | Date: 2026-03-21 | Authors: Orchestration Engineer*

---

## 1. Overview

The Query Orchestrator is the central routing and decision-making component that receives queries from external tools, determines the optimal retrieval strategy, executes queries against backend stores (TigerGraph, Qdrant, PostgreSQL), and returns unified results. The Ingestion Policy Model (IPM) provides dynamic configuration for ingestion pipelines based on repository characteristics and task type.

**Key goals**:
- **Intelligent routing**: Choose graph, vector, or hybrid retrieval automatically
- **Low latency**: P99 <500ms (graph), <100ms (vector)
- **Cache efficiency**: >40% cache hit rate for common queries
- **Cost-aware**: Minimize API calls and compute within budget
- **Adaptive**: IPM learns optimal ingestion strategies over time

---

## 2. Query Orchestrator Architecture

### 2.1 Component Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                    External Tools Layer                     │
│  (Claude Code, Gemini CLI, OpenCode, ForgeCode)            │
└───────────────────────────┬─────────────────────────────────┘
                            │ REST API (/query)
                            ▼
┌─────────────────────────────────────────────────────────────┐
│                   Query Orchestrator                        │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 1. Auth & Rate Limiting (FastAPI Middleware)        │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 2. Request Parsing & Validation (Pydantic)          │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 3. IPM Consultation (get_config)                    │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 4. Cache Lookup (Redis)                             │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 5. Query Rewriting & Optimization                   │  │
│  │    - Graph query parameter tuning                   │  │
│  │    - Hybrid search fusion                           │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 6. Backend Router                                   │  │
│  │    - Graph Query → TigerGraph                       │  │
│  │    - Vector Search → Qdrant                         │  │
│  │    - Summary Lookup → PostgreSQL                    │  │
│  │    - Hybrid → Both parallel + fusion                │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 7. Result Aggregation & Enrichment                  │  │
│  │    - Merge graph + vector results                   │  │
│  │    - Attach summaries from PostgreSQL               │  │
│  │    - Deduplicate, rank, trim                       │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┘  │
│  │ 8. Cache Storage (Redis)                             │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐  │
│  │ 9. Response Formatting & Logging                    │  │
│  └──────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
                            │ JSON Response
                            ▼
          ┌─────────────────────────────────┐
          │  Prometheus Metrics (scraped)  │
          │  Structured Logs (Loki)        │
          └─────────────────────────────────┘
```

### 2.2 Detailed Request Flow

**Step-by-step processing**:

1. **Auth & Rate Limiting** (1-2ms)
   - Validate API key
   - Check rate limit bucket
   - Reject if over quota: `429 Too Many Requests`

2. **Request Validation** (3-5ms)
   - Parse JSON body
   - Validate against Pydantic schemas
   - Ensure repo_id exists and is accessible
   - Return `400` on validation errors

3. **IPM Consultation** (5-10ms)
   - Call `IPM.get_config(repo_metadata, task_description)`
   - Returns config dict: `{summarization_depth, retrieval_strategy, context_allocation, selective_threshold}`
   - Config influences query rewriting and result processing
   - **Cached**: IPM configs cached per (repo_id, task_type) for 1 hour

4. **Cache Lookup** (1-3ms)
   - Generate cache key: `query:{sha256(request_body)}`
   - Check Redis: if hit and fresh (TTL 5 min), return cached result immediately
   - Log `cache_hit: true` to metrics

5. **Query Rewriting** (2-5ms)
   - **Graph queries**: optimize depth based on IPM config (cap at repo size)
   - **Hybrid queries**: determine fusion strategy (RRF vs weighted sum)
   - **Filters**: push down to backend for efficiency
   - **Pagination**: calculate optimal page size

6. **Backend Routing** (parallel execution):
   - **Graph only**: call TigerGraph query (e.g., `functions_calling`)
   - **Vector only**: call Qdrant search
   - **Summary lookup**: PostgreSQL direct query
   - **Hybrid**: launch graph + vector in parallel (asyncio.gather)

7. **Result Aggregation** (10-30ms):
   - **Graph results**: convert TigerGraph output to uniform format
   - **Vector results**: attach summaries from PostgreSQL cache
   - **Hybrid**: RRF fusion algorithm (k=60 constant)
   - **Deduplication**: merge results pointing to same function/class
   - **Ranking**: sort by composite score (graph proximity + vector similarity)
   - **Truncation**: keep top_k

8. **Logging & Metrics** (2-3ms):
   - Log structured JSON: task_id, repo_id, query_type, execution_time_ms, result_count, cache_hit
   - Record Prometheus histograms and counters
   - Track cost: approximate tokens used, backend calls

9. **Cache Storage** (async, 5-10ms):
   - Store result in Redis with TTL 300s
   - Cache key includes request params hash
   - Only cache results with <1000 entries (avoid huge cached sets)

10. **Return Response**: Total target latency: graph 300-500ms, vector 50-100ms, hybrid 200-400ms

---

## 3. Ingestion Policy Model (IPM) - Version 1

### 3.1 Purpose & Scope

The IPM decides **how to ingest** a repository for a given task, not **what to retrieve** for a specific query. It outputs a configuration that guides the ingestion pipeline (summarization depth, embedding strategy, indexing priorities) and the query orchestrator (retrieval strategy, context allocation).

**Decision space**:
- **Summarization depth**: `"file"` vs `"function"` vs `"class"`
- **Retrieval strategy**: `"graph_first"` vs `"vector_first"` vs `"hybrid_equal"`
- **Context allocation**: Dictionary specifying token budget split: `{"code": 0.4, "summaries": 0.3, "tests": 0.2, "docs": 0.1}`
- **Selective threshold**: Float [0,1] for when to trigger additional retrieval
- **Indexing priorities**: Which file types/languages to process first

### 3.2 Rule-Based IPM (v1)

Since we're starting simple and budget-constrained, v1 is a **rule-based decision engine**. v2 will use ML (offline RL) trained on collected logs.

**Input features** (extracted from repository and task):
```python
@dataclass
class IPMInput:
    repo_id: str
    repo_size_kb: int           # Total code size
    repo_size_loc: int          # Lines of code
    languages: Dict[str, int]   # {"python": 80%, "javascript": 20%}
    file_count: int
    function_count: int
    class_count: int
    avg_function_loc: float
    test_file_ratio: float      # % of files that are tests
    has_critical_dirs: bool     # Has src/core, src/auth, etc.
    churn_rate_30d: float       # Commits per day recent
    task_type: str              # From task classification (see below)
    task_description: str
    user_preferences: Optional[Dict]  # From user config (if any)
```

**Task type classification** (simple keyword matching + embedding similarity later):
```python
TASK_TYPE_TAXONOMY = {
    "bug_localization": [
        "fix", "bug", "error", "issue", "defect", "crash", "failure"
    ],
    "refactor": [
        "refactor", "renamed", "extract", "inline", "simplify", "cleanup"
    ],
    "feature_addition": [
        "add", "implement", "create", "new", "feature", "support for"
    ],
    "migration": [
        "migrate", "upgrade", "port", "convert", "change to"
    ],
    "security": [
        "security", "vulnerability", "CVE", "injection", "auth", "permission"
    ],
    "performance": [
        "performance", "optimize", "slow", "fast", "latency", "throughput"
    ],
    "test": [
        "test", "unit test", "integration test", "fixture", "mocked"
    ]
}

def classify_task_type(description: str) -> str:
    """Simple keyword-based classification"""
    desc_lower = description.lower()

    for task_type, keywords in TASK_TYPE_TAXONOMY.items():
        for kw in keywords:
            if kw in desc_lower:
                return task_type

    return "general"  # fallback
```

**Rule Engine**:

```python
class RuleBasedIPM:
    """
    Version 1: Hard-coded expert rules derived from research literature
    and practical experience. Each rule outputs a configuration fragment.
    """

    def get_config(self, input: IPMInput) -> IPMConfig:
        """Main entry: compute ingestion configuration"""

        config = IPMConfig()

        # Apply rules in order (later rules can override)
        config = self._rule_summarization_depth(input, config)
        config = self._rule_retrieval_strategy(input, config)
        config = self._rule_context_allocation(input, config)
        config = self._rule_indexing_priorities(input, config)
        config = self._rule_selective_threshold(input, config)

        return config

    def _rule_summarization_depth(self, input: IPMInput, config: IPMConfig) -> IPMConfig:
        """
        RULE: Summarization depth
        - Small repos (<10K LOC): file-level summaries sufficient
        - Medium (10K-100K LOC): function-level for hot paths, file-level elsewhere
        - Large (>100K LOC): full function-level required
        - Monorepos (>1M LOC): function + class-level, hierarchical rollups
        """
        if input.repo_size_loc < 10000:
            config.summarization_depth = "file"
        elif input.repo_size_loc < 100000:
            config.summarization_depth = "function_if_critical"
        else:
            config.summarization_depth = "function"

        # Override for security tasks: need fine-grained
        if input.task_type == "security":
            config.summarization_depth = "function"

        return config

    def _rule_retrieval_strategy(self, input: IPMInput, config: IPMConfig) -> IPMConfig:
        """
        RULE: Primary retrieval backend
        - Bug localization: graph_first (trace call chains)
        - Semantic search: vector_first (find similar code patterns)
        - Refactor/migration: hybrid_equal (need both structure + semantics)
        - Feature addition: depends on repo size (small→vector, large→hybrid)
        """
        task_type = input.task_type

        if task_type in ["bug_localization", "security"]:
            config.retrieval_strategy = "graph_first"  # Follow call chains
        elif task_type in ["refactor", "migration"]:
            config.retrieval_strategy = "hybrid_equal"
        elif task_type == "performance":
            config.retrieval_strategy = "hybrid_weighted"  # Weight vector 0.6
        else:  # general, feature_addition
            if input.repo_size_loc > 50000:
                config.retrieval_strategy = "hybrid_equal"
            else:
                config.retrieval_strategy = "vector_first"

        return config

    def _rule_context_allocation(self, input: IPMInput, config: IPMConfig) -> IPMConfig:
        """
        RULE: How to split context window (if relevant)
        For tasks needing code snippets, decide what fraction to allocate to:
        - Raw code (actual source)
        - Summaries (Meta-RAG style)
        - Tests (relevant test code)
        - Documentation (design docs, READMEs)

        Default split: 40% code, 30% summaries, 20% tests, 10% docs
        Adjust based on task type.
        """
        base_allocation = {
            "code": 0.4,
            "summaries": 0.3,
            "tests": 0.2,
            "docs": 0.1
        }

        if input.task_type == "bug_localization":
            # Need test code to understand expected behavior
            base_allocation["tests"] = 0.3
            base_allocation["docs"] = 0.05
        elif input.task_type == "refactor":
            # Need full code, summaries less helpful
            base_allocation["code"] = 0.6
            base_allocation["summaries"] = 0.2
        elif input.task_type == "feature_addition":
            # Need design docs
            base_allocation["docs"] = 0.2
            base_allocation["summaries"] = 0.25

        config.context_allocation = base_allocation
        return config

    def _rule_indexing_priorities(self, input: IPMInput, config: IPMConfig) -> IPMConfig:
        """
        RULE: What to index first when doing incremental ingestion
        Priority queue for ingestion workers.
        """
        # Determine which files are most important to index quickly
        priorities = []

        # Entry points first (main.py, app.py, index.js, etc.)
        priorities.append(r"^main\.(py|js|java|go|rs)$")
        priorities.append(r"^app\.(py|js)$")
        priorities.append(r"index\.(js|ts)$")

        # Security/auth modules next
        if "security" in input.task_type or input.has_critical_dirs:
            priorities.append(r"auth/")
            priorities.append(r"security/")
            priorities.append(r"middleware\.(py|js)$")

        # Core business logic
        priorities.append(r"core/")
        priorities.append(r"src/")
        priorities.append(r"lib/")

        # Tests last (lower priority)
        priorities.append(r"test/")
        priorities.append(r"spec/")

        config.indexing_priorities = priorities
        return config

    def _rule_selective_threshold(self, input: IPMConfig, config: IPMConfig) -> IPMConfig:
        """
        RULE: When to trigger additional retrieval during task execution
        (Adapted from Repoformer's retrieval decision module)

        Threshold: probability above which we retrieve additional context.
        High threshold = less retrieval, lower latency.
        Low threshold = more retrieval, higher accuracy (potentially).
        """
        # Base threshold
        threshold = 0.7

        # Adjust based on task complexity
        if input.task_type in ["refactor", "migration"]:
            threshold = 0.6  # More retrieval needed
        elif input.task_type == "bug_localization":
            threshold = 0.8  # Selective retrieval works well

        # Adjust based on repo size (smaller repos: retrieve more freely)
        if input.repo_size_loc < 10000:
            threshold = threshold - 0.1

        config.selective_retrieval_threshold = threshold
        return config
```

**Configuration data class**:
```python
@dataclass
class IPMConfig:
    summarization_depth: str = "function"  # file, function, function_if_critical
    retrieval_strategy: str = "hybrid_equal"  # graph_first, vector_first, hybrid_equal, hybrid_weighted
    context_allocation: Dict[str, float] = field(default_factory=lambda: {
        "code": 0.4,
        "summaries": 0.3,
        "tests": 0.2,
        "docs": 0.1
    })
    indexing_priorities: List[str] = field(default_factory=list)
    selective_retrieval_threshold: float = 0.7
    metadata: Dict[str, Any] = field(default_factory=dict)
```

---

## 4. Query Optimizer & Rewriting

### 4.1 Graph Query Optimization

**Parameter tuning based on repo characteristics**:

```python
class GraphQueryOptimizer:
    """
    Optimize graph query parameters before sending to TigerGraph
    """

    def optimize_params(self, raw_query: Dict, repo_metadata: Dict, ipm_config: IPMConfig) -> Dict:
        """
        Adjust query parameters for better performance:
        - Depth limiting: large repos → smaller depth to avoid explosion
        - Direction: based on task type
        - Result limit: scale with repo size
        """
        optimized = raw_query.copy()

        # Adjust depth based on repo size
        requested_depth = optimized.get("depth", 2)
        max_depth = self._compute_max_depth(repo_metadata["size_loc"], ipm_config)
        optimized["depth"] = min(requested_depth, max_depth)

        # Impose reasonable limits
        optimized["depth"] = max(1, min(5, optimized["depth"]))

        # Adjust max_results based on repo size
        if "max_results" in optimized:
            max_results = self._compute_result_limit(repo_metadata)
            optimized["max_results"] = min(optimized["max_results"], max_results)

        # Add timeout parameter for TigerGraph
        optimized["timeout_ms"] = 2000  # Fail fast

        return optimized

    def _compute_max_depth(self, repo_size_loc: int, ipm_config: IPMConfig) -> int:
        """Prevent query explosion on large repos"""
        if repo_size_loc < 10000:
            return min(5, ipm_config.max_depth if hasattr(ipm_config, 'max_depth') else 3)
        elif repo_size_loc < 100000:
            return 3
        else:
            return 2  #Cap depth for monorepos
```

### 4.2 Hybrid Search Fusion

```python
def reciprocal_rank_fusion(vector_results: List[Dict], graph_results: List[Dict],
                          k: int = 60) -> List[Dict]:
    """
    Combine results from vector and graph retrieval using RRF.
    Scores from each modality are converted to RRF scores: 1/(k+rank)
    Then summed across modalities.
    """
    scores = defaultdict(float)
    result_map = {}

    # Vector results (assume sorted by vector similarity descending)
    for rank, result in enumerate(vector_results):
        node_id = result["node_id"]
        scores[node_id] += 1.0 / (k + rank)
        result_map[node_id] = result  # Store for later

    # Graph results (sorted by graph relevance: call chain proximity)
    for rank, result in enumerate(graph_results):
        node_id = result["node_id"]
        scores[node_id] += 1.0 / (k + rank)
        if node_id not in result_map:
            result_map[node_id] = result

    # Sort by fused score
    ranked_ids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)

    # Return merged results
    final = []
    for node_id in ranked_ids:
        result = result_map[node_id].copy()
        result["fused_score"] = scores[node_id]
        result["vector_rank"] = next((i for i, r in enumerate(vector_results) if r["node_id"] == node_id), None)
        result["graph_rank"] = next((i for i, r in enumerate(graph_results) if r["node_id"] == node_id), None)
        final.append(result)

    return final
```

**Weighted fusion** (if IPM decides one modality is more trusted):
```python
def weighted_fusion(vector_results: List[Dict], graph_results: List[Dict],
                    vector_weight: float = 0.6, graph_weight: float = 0.4) -> List[Dict]:
    """Linear combination of normalized scores"""
    scores = defaultdict(float)
    result_map = {}

    # Normalize vector scores to [0,1]
    if vector_results:
        max_vector_score = max(r.get("score", 0) for r in vector_results)
        min_vector_score = min(r.get("score", 0) for r in vector_results)
        vector_range = max_vector_score - min_vector_score or 1.0

    for rank, result in enumerate(vector_results):
        node_id = result["node_id"]
        normalized = (result["score"] - min_vector_score) / vector_range
        scores[node_id] += normalized * vector_weight
        result_map[node_id] = result

    # Normalize graph scores (using call chain distance)
    if graph_results:
        max_dist = max(r.get("distance", 0) for r in graph_results)
        for result in graph_results:
            node_id = result["node_id"]
            # Convert distance to proximity (closer = higher score)
            proximity = 1.0 - (result.get("distance", 0) / max_dist if max_dist > 0 else 0)
            scores[node_id] += proximity * graph_weight
            if node_id not in result_map:
                result_map[node_id] = result

    ranked_ids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
    return [result_map[node_id] for node_id in ranked_ids]
```

---

## 5. Caching Layer Design

### 5.1 Redis Schema

**Key naming conventions**:
```
query:{hash}:{repo_id}                # Query result cache (5 min TTL)
summary:{node_id}:{repo_id}           # Node summary (30 day TTL)
graph:{seed}:{depth}:{dir}:{repo_id}  # Graph traversal (10 min TTL)
embedding:{node_id}:{repo_id}         # Embedding vector (90 day TTL)
ipm_config:{repo_id}:{task_type_hash} # IPM decisions (1 hour TTL)
```

**Cache policies**:

| Cache Type | TTL | Max Entries | Eviction Policy | Purpose |
|------------|-----|-------------|-----------------|---------|
| Query results | 300s | Unlimited | LRU | Avoid recomputing same query |
| Summaries | 30d | Unlimited | None (expire only) | Stable, rarely change |
| Graph traversals | 600s | 100K | LRU | Intermediate call chains |
| Embeddings | 90d | Unlimited | None | Precomputed vectors |
| IPM configs | 3600s | 10K | LRU | Avoid repeated IPM calls |

### 5.2 Cache Invalidation

**Triggers**:
- Repo ingestion completed → flush all caches for that repo
- Manual purge via admin endpoint `POST /admin/cache/purge?repo_id=xxx`
- TTL expiration (default)

**Implementation**:
```python
class CacheManager:
    def __init__(self, redis_client):
        self.redis = redis_client

    def get_query(self, request_hash: str, repo_id: str):
        key = f"query:{request_hash}:{repo_id}"
        return self.redis.get(key)

    def set_query(self, request_hash: str, repo_id: str, result: Dict, ttl: int = 300):
        key = f"query:{request_hash}:{repo_id}"
        self.redis.setex(key, ttl, json.dumps(result))

    def purge_repo(self, repo_id: str):
        """Delete all cache entries for a repository"""
        pattern = f"query:*:{repo_id}"
        keys = self.redis.keys(pattern)
        if keys:
            self.redis.delete(*keys)

        pattern = f"summary:*:{repo_id}"
        keys = self.redis.keys(pattern)
        if keys:
            self.redis.delete(*keys)

        pattern = f"graph:*:{repo_id}"
        keys = self.redis.keys(pattern)
        if keys:
            self.redis.delete(*keys)
```

---

## 6. Fallback & Error Handling

### 6.1 Backend Unavailability

**Circuit breaker pattern** for each backend:

```python
class CircuitBreaker:
    """
    Prevent hammering failed backends. Trip after N consecutive errors.
    """
    def __init__(self, failure_threshold: int = 5, recovery_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time = None
        self.state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN

    async def call(self, func, *args, **kwargs):
        if self.state == "OPEN":
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = "HALF_OPEN"
            else:
                raise BackendUnavailableError("Circuit breaker OPEN")

        try:
            result = await func(*args, **kwargs)
            self._reset()
            return result
        except Exception as e:
            self._record_failure()
            raise

    def _record_failure(self):
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.failure_threshold:
            self.state = "OPEN"

    def _reset(self):
        self.failure_count = 0
        self.state = "CLOSED"
```

**Backend priority with fallbacks**:
- **Primary**: TigerGraph (graph), Qdrant (vector)
- **Fallback**: If primary fails, try PostgreSQL (slower but often more available)
- **Degraded mode**: If all backends fail, return cached results if available, else `503`

### 6.2 Timeout Handling

- TigerGraph queries: timeout 2000ms
- Qdrant search: timeout 1000ms
- PostgreSQL lookups: timeout 500ms
- Overall request timeout: 5000ms (return partial results if some backends succeed)

---

## 7. Observability & Metrics

### 7.1 Prometheus Metrics

```python
from prometheus_client import Histogram, Counter, Gauge

# Latency histograms
QUERY_DURATION = Histogram(
    'code_ingest_query_duration_seconds',
    'Query latency by type',
    ['query_type', 'backend'],
    buckets=(0.01, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0)
)

# Request counters
QUERIES_TOTAL = Counter(
    'code_ingest_queries_total',
    'Total queries by type and status',
    ['query_type', 'status', 'cache_hit']
)

# Backend errors
BACKEND_ERRORS = Counter(
    'code_ingest_backend_errors_total',
    'Backend connection errors',
    ['backend', 'error_type']
)

# Cache metrics
CACHE_HITS = Counter('code_ingest_cache_hits_total', 'Cache hits', ['cache_type'])
CACHE_MISSES = Counter('code_ingest_cache_misses_total', 'Cache misses', ['cache_type'])

# IPM decisions
IPM_DECISIONS = Counter(
    'code_ingest_ipm_decisions_total',
    'IPM configuration choices',
    ['repo_id', 'task_type', 'summarization_depth', 'retrieval_strategy']
)

# Cost tracking
API_COST_USD = Counter(
    'code_ingest_api_costs_total',
    'Cumulative API costs in USD',
    ['service']  # haiku, openai, etc.
)

# Active connections
ACTIVE_CONNECTIONS = Gauge('code_ingest_active_connections', 'Current active connections')
```

### 7.2 Structured Logging

```python
import logging
import json_log_formatter

formatter = json_log_formatter.JSONFormatter()
handler = logging.StreamHandler()
handler.setFormatter(formatter)
logger = logging.getLogger()
logger.addHandler(handler)
logger.setLevel(logging.INFO)

# Example log entry:
{
  "timestamp": "2025-03-21T12:34:56Z",
  "level": "INFO",
  "event": "query",
  "task_id": "uuid",
  "repo_id": "uuid",
  "query_type": "hybrid",
  "execution_time_ms": 142,
  "backend_used": "tigergraph+qdrant",
  "cache_hit": false,
  "result_count": 20,
  "ipm_config": {"summarization_depth": "function", "retrieval_strategy": "hybrid_equal"},
  "user_agent": "claude-code/0.1.234",
  "request_id": "uuid"
}
```

---

## 8. Performance SLAs & SLOs

| Metric | Target | Monitoring |
|--------|--------|------------|
| Graph query P50 latency | <200ms | Histogram `code_ingest_query_duration_seconds{query_type="graph"}` |
| Graph query P99 latency | <500ms | Same |
| Vector query P50 latency | <50ms | Histogram `{query_type="vector"}` |
| Vector query P99 latency | <100ms | Same |
| Cache hit rate | >40% | Counter ratio `cache_hits / total` |
| Error rate | <1% | Counter `queries_total{status=~"5.."}` |
| Availability | 99.9% | Uptime checks (HTTP GET /health) |
| IPM decision latency | <10ms | Custom metric |

Alerting thresholds:
- P99 graph latency > 1s for 5 minutes → critical
- Cache hit rate < 20% for 10 minutes → warning
- Error rate > 5% for 2 minutes → critical
- API cost per day > $5 → warning (budget alert)

---

## 9. Implementation Roadmap

**Phase 1 (Week 1-2): Core Orchestrator**
- FastAPI skeleton with basic routing
- Simple backend routing (no IPM yet)
- Metrics and logging

**Phase 2 (Week 3-4): Caching & Optimization**
- Redis integration
- Query rewriting and optimization
- Performance tuning to meet latency targets

**Phase 3 (Week 5-6): IPM Integration**
- Rule-based IPM implementation
- Config caching
- A/B testing framework for IPM decisions

**Phase 4 (Week 7-8): Observability & Hardening**
- Full metrics suite
- Error handling and circuit breakers
- Load testing and performance validation

---

## 10. Next Steps & Open Questions

- Implement query result pagination for large result sets?
- Add streaming responses for progressive result delivery?
- Support batched queries (multiple query types in one request)?
- Design IPM v2 ML model architecture (offline RL)?
- Implement query suggestions/auto-complete for tool users?

---

**Status**: Ready for implementation after design approval.
