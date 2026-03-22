# API Layer & Tool Adapters Design

*Version: 1.0 | Date: 2026-03-21 | Authors: API Specialist*

---

## 1. Overview

This document specifies the REST API layer and tool adapters for the Code Ingestion System. The API serves as the interface between external coding tools (Claude Code, Gemini CLI, OpenCode, ForgeCode) and the internal ingestion/query infrastructure (TigerGraph, Qdrant, PostgreSQL).

**Key goals**:
- **Tool-agnostic**: External tools use simple, well-documented protocols
- **Low latency**: P99 query latency <500ms for graph queries, <100ms for vector search
- **Scalable**: Support thousands of concurrent tool sessions
- **Cost-aware**: Built-in rate limiting and usage tracking within $250 budget

---

## 2. REST API Specification

### 2.1 Base URL & Authentication

**Base URL**: `https://api.code-ingest.example.com/v1`

**Authentication**: API Key Bearer token
```
Authorization: Bearer <your-api-key>
```

API keys are provisioned per organization/team. Each key has rate limits and budget quotas.

### 2.2 Core Endpoints

#### POST /query

Main query endpoint for retrieval-augmented code tasks.

**Request**:
```json
{
  "task_id": "uuid",                    // Optional: for logging/analytics
  "repo_id": "repository-uuid",
  "query_type": "graph" | "vector" | "hybrid" | "summary_lookup",
  "query": "string",                    // Natural language query (for vector/hybrid)
  "graph_query": {                      // Only for graph queries
    "seed_function": "function_name",
    "depth": 3,
    "direction": "both" | "calls" | "called_by"
  },
  "filters": {                          // Optional result filters
    "element_type": ["function", "class"],
    "language": "python",
    "file_path": "src/auth/"
  },
  "top_k": 20,
  "include_summaries": true,
  "include_code_snippets": false
}
```

**Response** (200 OK):
```json
{
  "task_id": "uuid",
  "query_type": "hybrid",
  "results": [
    {
      "node_id": "uuid",
      "element_type": "function",
      "name": "authenticate_user",
      "file_path": "src/auth/middleware.py",
      "summary": "Validates JWT token and attaches user to request context",
      "score": 0.89,
      "code_snippet": "def authenticate_user(token: str) -> User: ..."  // Only if requested
    }
  ],
  "backend_used": "qdrant+tigergraph",
  "execution_time_ms": 142,
  "cache_hit": false,
  "total_candidates": 1543,
  "warnings": []
}
```

**Errors**:
- `400 Bad Request`: Invalid parameters or repo not found
- `429 Too Many Requests`: Rate limit exceeded
- `503 Service Unavailable`: Backend unavailable, retry later

---

#### POST /ingest

Trigger ingestion for a repository. Returns immediately with job ID; ingestion runs asynchronously.

**Request**:
```json
{
  "repo_url": "https://github.com/example/repo.git",
  "branch": "main",                     // Optional, default: repo's default branch
  "force": false,                       // Re-ingest even if fresh
  "summarization_depth": "auto" | "function" | "file",
  "deep_summary_budget_usd": 5.00       // Optional cap on Claude Haiku spend
}
```

**Response** (202 Accepted):
```json
{
  "job_id": "uuid",
  "repo_id": "uuid",
  "status": "queued",
  "estimated_duration_seconds": 300,
  "message": "Ingestion started. Check /ingest/{job_id} for status"
}
```

**Check status**: `GET /ingest/{job_id}`

Response:
```json
{
  "job_id": "uuid",
  "repo_id": "uuid",
  "status": "running" | "completed" | "failed",
  "progress": {
    "files_parsed": 1240,
    "total_files": 1500,
    "summaries_generated": 5400,
    "vectors_indexed": 5400,
    "graph_nodes_loaded": 7000,
    "current_stage": "indexing_vectors"
  },
  "started_at": "2025-03-21T10:00:00Z",
  "completed_at": null,
  "errors": [],
  "cost_usd_so_far": 1.23
}
```

---

#### GET /status/{repo_id}

Get repository ingestion status and statistics.

**Response** (200 OK):
```json
{
  "repo_id": "uuid",
  "repo_url": "https://github.com/example/repo.git",
  "last_ingested": "2025-03-21T12:34:56Z",
  "ingestion_status": "fresh" | "stale" | "never",
  "commit_hash": "abc123...",
  "statistics": {
    "files": 1500,
    "functions": 5400,
    "classes": 320,
    "total_lines": 250000,
    "languages": {
      "python": 1200,
      "javascript": 300
    }
  },
  "freshness_hours": 6,
  "next_auto_ingestion": "2025-03-21T18:00:00Z"
}
```

---

#### GET /metrics

Prometheus-formatted metrics for monitoring.

**Response** (text/plain):
```
# HELP code_ingest_query_duration_seconds Query latency histogram
# TYPE code_ingest_query_duration_seconds histogram
code_ingest_query_duration_seconds_bucket{query_type="graph",le="0.1"} 45
code_ingest_query_duration_seconds_bucket{query_type="graph",le="0.5"} 342
...

# HELP code_ingest_api_costs_total Cumulative API cost in USD
# TYPE code_ingest_api_costs_total counter
code_ingest_api_costs_total{service="haiku"} 12.34
...
```

---

## 3. Tool Adapter Specifications

External coding tools invoke functionality via standardized tool schemas. These adapters translate tool calls into REST API requests.

### 3.1 Claude Code Tool: `graph_query`

**Tool definition** ( Claude's tool calling format):
```json
{
  "name": "graph_query",
  "description": "Query the code graph for structural relationships: calls, imports, inheritance, data flow",
  "input_schema": {
    "type": "object",
    "properties": {
      "seed": {
        "type": "string",
        "description": "Function or file name to start query from"
      },
      "depth": {
        "type": "integer",
        "minimum": 1,
        "maximum": 5,
        "default": 2
      },
      "direction": {
        "type": "string",
        "enum": ["calls", "called_by", "both"],
        "default": "both"
      },
      "max_results": {
        "type": "integer",
        "minimum": 1,
        "maximum": 100,
        "default": 20
      }
    },
    "required": ["seed"]
  }
}
```

**Implementation notes**:
- Claude Code constructs this tool definition in its `claude.md` or via `/tools` command
- Our system registers it with Claude Code as an available tool
- When Claude calls `graph_query`, the adapter translates to `/query` with `query_type=graph`
- Results are formatted back into Claude's expected result structure

**Example Claude Code usage**:
```
/tool: graph_query
  seed: "authenticate_user"
  depth: 2
  direction: "both"
```

**Adapter translation**:
```python
def handle_graph_query(params: Dict) -> Dict:
    api_request = {
        "repo_id": get_current_repo_id(),
        "query_type": "graph",
        "graph_query": {
            "seed_function": params["seed"],
            "depth": params.get("depth", 2),
            "direction": params.get("direction", "both")
        },
        "top_k": params.get("max_results", 20)
    }
    response = requests.post(f"{API_BASE}/query", json=api_request)
    return format_for_claude(response.json())
```

---

### 3.2 Claude Code Tool: `vector_search`

```json
{
  "name": "vector_search",
  "description": "Semantic search over code using natural language",
  "input_schema": {
    "type": "object",
    "properties": {
      "query": {
        "type": "string",
        "description": "Natural language description of code you're looking for"
      },
      "element_types": {
        "type": "array",
        "items": {"type": "string", "enum": ["function", "class", "file", "symbol"]},
        "default": ["function", "class"]
      },
      "filters": {
        "type": "object",
        "properties": {
          "language": {"type": "string"},
          "file_path": {"type": "string"}
        }
      },
      "top_k": {
        "type": "integer",
        "minimum": 1,
        "maximum": 100,
        "default": 10
      }
    },
    "required": ["query"]
  }
}
```

**Translation**:
```python
def handle_vector_search(params: Dict) -> Dict:
    api_request = {
        "repo_id": get_current_repo_id(),
        "query_type": "vector",
        "query": params["query"],
        "filters": params.get("filters", {}),
        "top_k": params.get("top_k", 10)
    }
    response = requests.post(f"{API_BASE}/query", json=api_request)
    return format_for_claude(response.json())
```

---

### 3.3 Claude Code Tool: `get_summaries`

Retrieve pre-generated summaries for files/functions without querying.

```json
{
  "name": "get_summaries",
  "description": "Fetch stored summaries for specified code elements",
  "input_schema": {
    "type": "object",
    "properties": {
      "file_paths": {
        "type": "array",
        "items": {"type": "string"}
      },
      "function_names": {
        "type": "array",
        "items": {"type": "string"}
      },
      "include_snippets": {
        "type": "boolean",
        "default": false
      }
    },
    "required": []
  }
}
```

**Implementation**: Direct PostgreSQL lookup via API's summary cache.

---

### 3.4 Gemini CLI Adapter

Gemini CLI uses a different tool invocation model (may differ). The adapter pattern remains the same: translate Gemini's tool calls to our REST API.

**Example**:
```python
# Gemini's format (hypothetical)
gemini_request = {
    "tools": [
        {"name": "CodeGraph.query", "arguments": {"seed": "main", "depth": 3}}
    ]
}

# Adapter
def handle_gemini_tool(tool_name: str, arguments: Dict) -> Dict:
    if tool_name == "CodeGraph.query":
        return handle_graph_query(arguments)
    elif tool_name == "CodeSearch.semantic":
        return handle_vector_search(arguments)
    else:
        raise UnknownToolError(tool_name)
```

Gemini adapter registers as a proxy that Gemini CLI talks to locally (Unix socket or localhost:port).

---

### 3.5 OpenCode / ForgeCode Adapters

These tools may use:
- **Standard Input/Output** (JSON-RPC over stdin/stdout)
- **Local HTTP server** (localhost port)
- ** Extension Host** (VS Code extension protocol)

Adapter implementations for each platform will follow the same translation logic but adapt to the transport protocol.

**Common abstract interface**:
```python
class ToolAdapter(ABC):
    @abstractmethod
    def handle_call(self, tool_name: str, arguments: Dict) -> Dict:
        """Translate tool call to REST API call and return result"""
        pass

    @abstractmethod
    def register(self):
        """Make tool available to the external agent"""
        pass
```

---

## 4. API Implementation Details

### 4.1 Technology Stack

- **Framework**: FastAPI (async Python, automatic OpenAPI generation)
- **ASGI server**: Uvicorn with multiple workers
- **Authentication**: API key middleware (custom) + optional OAuth2 (future)
- **Rate limiting**: Token bucket algorithm using Redis
- **Request logging**: Structured JSON logs to stdout (for Loki)
- **Metrics**: Prometheus client library exposing `/metrics`

### 4.2 Request Lifecycle

```
┌─────────────┐
│   Client    │
│  (Claude)   │
└──────┬──────┘
       │ 1. POST /query with JSON
       ▼
┌─────────────────────┐
│   FastAPI Routes    │
│  - Auth validation  │
│  - Rate limiting    │
│  - Request logging  │
└─────────┬───────────┘
          │ 2. Parse, validate
          ▼
┌─────────────────────┐
│ Query Orchestrator  │
│  - Route to backend │
│  - Apply IPM config │
│  - Cache lookup/set │
└─────────┬───────────┘
          │ 3. Backend call(s)
          ▼
┌─────────────────────┐
│  TigerGraph /       │
│  Qdrant /           │
│  PostgreSQL         │
└─────────┬───────────┘
          │ 4. Results
          ▼
┌─────────────────────┐
│  Format & enrich    │
│  (add summaries)    │
└─────────┬───────────┘
          │ 5. Response JSON
          ▼
┌─────────────┐
│   Client    │
└─────────────┘
```

### 4.3 Rate Limiting Strategy

**Per-API-key quotas**:
- **Burst**: 50 requests
- **Sustained**: 10 req/sec (token bucket)
- **Daily budget**: $10 equivalent (tracked via internal cost accounting)

**Implementation**:
```python
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)  # Override with API key

@app.post("/query")
@limiter.limit("10/second;job=query")
async def query_endpoint(request: QueryRequest):
    ...
```

For API-key-based limits, use custom key func:
```python
def get_api_key(request: Request):
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth.split()[1]
    return get_remote_address(request)

limiter = Limiter(key_func=get_api_key)
```

### 4.4 Caching Strategy

**Multi-level caching**:

1. **Query result cache** (Redis, 5 min TTL):
   - Key: `query:{sha256(query_params)}`
   - Store: Full result set
   - Used for repeated queries (common searches like "main function")

2. **Summary cache** (Redis + PostgreSQL):
   - Key: `summary:{node_id}`
   - TTL: 30 days (summaries rarely change)
   - Backed by PostgreSQL for persistence

3. **Graph traversal cache** (Redis, 10 min TTL):
   - Key: `graph:{seed}:{depth}:{direction}`
   - Useful: call graphs don't change often unless code changes

4. **Embedding cache** (PostgreSQL + Redis):
   - Store computed embeddings per node
   - Reuse if code unchanged (detect via hash)

**Cache invalidation**:
- On ingestion completion for a repo: purge all caches for that repo
- TTL-based expiration as fallback
- Manual purge via `POST /admin/cache/purge?repo_id=xxx`

### 4.5 Error Handling & Observability

**Structured logging**:
```json
{
  "timestamp": "2025-03-21T12:34:56Z",
  "level": "INFO",
  "event": "query",
  "task_id": "uuid",
  "repo_id": "uuid",
  "query_type": "graph",
  "execution_time_ms": 142,
  "backend_used": "tigergraph",
  "cache_hit": false,
  "result_count": 20,
  "user_agent": "claude-code/0.1.234"
}
```

**Metrics exposed** (Prometheus):
- `code_ingest_query_duration_seconds` (histogram by query_type)
- `code_ingest_queries_total` (counter by query_type, cache_hit, status)
- `code_ingest_api_costs_total` (counter by cost_type)
- `code_ingest_rate_limit_hits_total` (counter by api_key)
- `code_ingest_backend_errors_total` (counter by backend, error_type)

**Alerting rules** (Prometheus):
```yaml
- alert: HighQueryLatency
  expr: histogram_quantile(0.99, rate(code_ingest_query_duration_seconds_bucket[5m])) > 1.0
  for: 2m
  annotations:
    summary: "P99 query latency > 1s"

- alert: HighErrorRate
  expr: rate(code_ingest_queries_total{status=~"5.."}[5m]) / rate(code_ingest_queries_total[5m]) > 0.05
  for: 5m
  annotations:
    summary: "Error rate > 5%"
```

---

## 5. OpenAPI Specification (Summary)

The full OpenAPI spec will be auto-generated by FastAPI and available at `/openapi.json`. Key schemas:

**QueryRequest**:
```json
{
  "type": "object",
  "required": ["repo_id", "query_type"],
  "properties": {
    "task_id": {"type": "string", "format": "uuid"},
    "repo_id": {"type": "string", "format": "uuid"},
    "query_type": {"type": "string", "enum": ["graph", "vector", "hybrid", "summary_lookup"]},
    "query": {"type": "string"},
    "graph_query": {"$ref": "#/components/schemas/GraphQuery"},
    "filters": {"$ref": "#/components/schemas/QueryFilters"},
    "top_k": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
    "include_summaries": {"type": "boolean", "default": true},
    "include_code_snippets": {"type": "boolean", "default": false}
  }
}
```

**GraphQuery**:
```json
{
  "type": "object",
  "required": ["seed_function"],
  "properties": {
    "seed_function": {"type": "string"},
    "depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 2},
    "direction": {"type": "string", "enum": ["calls", "called_by", "both"], "default": "both"}
  }
}
```

**QueryFilters**:
```json
{
  "type": "object",
  "properties": {
    "element_type": {
      "type": "array",
      "items": {"type": "string", "enum": ["file", "function", "class", "symbol"]}
    },
    "language": {"type": "string"},
    "file_path": {"type": "string"}
  }
}
```

---

## 6. Security Considerations

- **API keys** stored hashed in PostgreSQL (bcrypt)
- **TLS mandatory** for all communications
- **Input validation** on all endpoints (Pydantic models)
- **SQL injection prevention**: Use parameterized queries only
- **DoS protection**: Rate limits + request size limits (max 1MB JSON)
- **Audit logging**: All queries logged with API key, IP, repo_id

---

## 7. Next Steps & Open Questions

- Implement OAuth2 for enterprise SSO integration?
- Support streaming responses for large result sets?
- Add GraphQL endpoint as alternative to REST?
- Implement batching for `/query` to fetch multiple query types in one call?

---

**Status**: Ready for implementation after design approval.
