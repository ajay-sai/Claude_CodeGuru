# Quality Validation & Testing Framework Design

*Version: 1.0 | Date: 2026-03-21 | Authors: Quality Engineer*

---

## 1. Overview

This document specifies a comprehensive testing and quality assurance strategy for the code ingestion system. Given the complexity of the pipeline (CPG construction, summarization, embedding generation, multi-backend storage) and the research-grade performance targets, we need rigorous validation at every layer.

**Testing goals**:
- **Correctness**: Ensure each component produces accurate, expected outputs
- **Performance**: Meet latency targets (<500ms graph, <100ms vector) and throughput (>5K LOC/sec ingestion)
- **Reliability**: <1% failure rate on ingestion, <0.1% data corruption
- **Regression prevention**: Golden datasets ensure future changes don't break working functionality
- **Benchmark reproducibility**: Evaluation results must be reproducible across environments

---

## 2. Testing Strategy Pyramid

```
                    ┌─────────────────────┐
                    │   End-to-End /      │
                    │   Integration Tests │  ~10 tests, expensive, run nightly
                    └─────────────────────┘
                           ▲
                    ┌─────────────────────┐
                    │   Component Tests   │  ~50 tests, medium cost, run on PR
                    └─────────────────────┘
                           ▲
                    ┌─────────────────────┐
                    │   Unit Tests        │  ~200 tests, fast, run every commit
                    └─────────────────────┘
                           ▲
                    ┌─────────────────────┐
                    │   Property Tests    │  ~20 test suites, generative testing
                    └─────────────────────┘
```

We aim for:
- **Unit test coverage**: 90%+ statements, 85%+ branches
- **Integration tests**: Cover all major workflows (ingestion, query, update)
- **Performance tests**: Established baselines with regression thresholds

---

## 3. Unit Testing

### 3.1 Test Fixtures & Test Data

**Codebase fixtures** (stored in `tests/fixtures/repos/`):

| Fixture Name | LOC | Languages | Structure | Purpose |
|--------------|-----|-----------|-----------|---------|
| `tiny-hello/` | 50 | Python | Single function | Basic smoke tests |
| `small-python/` | 500 | Python | 5 files, simple imports | AST parsing, basic CPG |
| `medium-mixed/` | 5K | Python+JS | Multi-module, imports | Cross-file edges, embedding quality |
| `large-django/` | 50K | Python | Django app, complex | Performance, scalability |
| `large-monorepo-subset/` | 500K | Multiple | Chromium subset | Stress testing |
| `edgecases/` | - | Mixed | Malformed syntax, Unicodes | Robustness, error handling |

**Management**: Fixtures are Git submodules or downloaded from curated test repo URLs. CI downloads once and caches.

### 3.2 Component Unit Tests

#### 3.2.1 CPG Builder Tests

```python
# tests/unit/test_cpg_builder.py
import pytest
from cpg_builder import CPGBuilder

def test_build_single_function_creates_correct_nodes():
    """Given a simple Python function, verify nodes and edges"""
    source = """
def add(a, b):
    return a + b
"""
    builder = CPGBuilder()
    nodes, edges = builder.process_string(source, language="python", file_path="test.py")

    # Should have Function node
    func_nodes = [n for n in nodes if n.node_type == "function"]
    assert len(func_nodes) == 1
    assert func_nodes[0].name == "add"

    # Should have Parameter symbols
    param_symbols = [n for n in nodes if n.node_type == "symbol" and n.name in ["a", "b"]]
    assert len(param_symbols) == 2

    # Should have DEFINES edge from function to parameters
    def_edges = [e for e in edges if e.edge_type == "DEFINES"]
    assert len(def_edges) == 2

def test_imports_create_import_edges():
    """Import statements create Imports edges between File nodes"""
    sources = {
        "module_a.py": "from module_b import helper",
        "module_b.py": "def helper(): pass"
    }
    builder = CPGBuilder()
    cpg = builder.build_multiple_files(sources)

    # Find File nodes
    file_a = next(n for n in cpg.nodes if n.file_path == "module_a.py")
    file_b = next(n for n in cpg.nodes if n.file_path == "module_b.py")

    # Should have Imports edge from A to B
    import_edges = [e for e in cpg.edges if e.edge_type == "Imports"]
    assert any(e.source_id == file_a.id and e.target_id == file_b.id for e in import_edges)

def test_invalid_syntax_raises_parse_error():
    """Malformed code should raise ParseError, not crash"""
    invalid_code = "def broken(:\n    pass"
    builder = CPGBuilder()

    with pytest.raises(ParseError) as excinfo:
        builder.process_string(invalid_code, language="python")

    assert "syntax error" in str(excinfo.value).lower()

def test_cpg_roundtrip_consistency():
    """CPG should preserve all information needed to reconstruct original AST"""
    source = load_fixture("small-python/main.py")
    builder = CPGBuilder()
    cpg1 = builder.process_file(source.file_path)

    # Serialize to protobuf and back
    serialized = cpg1.to_protobuf()
    cpg2 = CPG.from_protobuf(serialized)

    # Nodes and edges should match exactly
    assert len(cpg1.nodes) == len(cpg2.nodes)
    assert len(cpg1.edges) == len(cpg2.edges)

    # Code snippets preserved
    for n1, n2 in zip(cpg1.nodes, cpg2.nodes):
        assert n1.code_snippet == n2.code_snippet
```

#### 3.2.2 Summarization Tests

```python
# tests/unit/test_summarizer.py
import pytest
from summarization_agent import SummarizationAgent

def test_function_summary_contains_purpose():
    """Summary should describe what function does, not just restate code"""
    code = """
def calculate_total(price, tax_rate):
    total = price * (1 + tax_rate)
    return round(total, 2)
"""
    agent = SummarizationAgent(model="code-llama-13b")  # Or mock
    summary = agent.summarize_function(code, language="python")

    assert "total" in summary.lower()
    assert "price" in summary.lower()
    assert "tax" in summary.lower()
    # Should not contain code tokens like "round" as main subject

def test_quick_vs_deep_summary_quality():
    """Quick summaries should be adequate for simple functions; deep for complex ones"""
    simple_code = "def get_x(): return self.x"
    complex_code = load_fixture("large-django/auth_backend.py")

    quick_summary = summarizer.quick_summarize(simple_code)
    deep_summary = summarizer.deep_summarize(complex_code)

    # Simple function: quick summary should be sufficient (shorter)
    assert len(quick_summary.split()) < 50

    # Complex function: deep summary should be more detailed
    assert len(deep_summary.split()) > 100

def test_summary_cache_hit():
    """Same code should return cached summary"""
    code = load_fixture("small-python/helper.py")
    agent = SummarizationAgent(use_cache=True)

    summary1 = agent.summarize_file(code)
    summary2 = agent.summarize_file(code)  # Should hit cache

    assert summary1 == summary2
    assert agent.cache.hit_count == 1

def test_summary_model_selection_based_on_criticality():
    """Critical functions should use deep model; others use quick"""
    agent = SummarizationAgent(hybrid=True)

    trivial = "def foo(): pass"
    critical = load_fixture("large-django/payment/processor.py")  # marked critical

    # Mock the model selection logic to verify assignment
    model_used_trivial = agent.select_model(trivial)
    model_used_critical = agent.select_model(critical)

    assert model_used_trivial == agent.quick_model
    assert model_used_critical == agent.deep_model
```

#### 3.2.3 Embedding Generator Tests

```python
# tests/unit/test_embeddings.py
import pytest
import numpy as np
from embedding_generator import EmbeddingGenerator

def test_embedding_dimensions():
    """CodeBERT should produce 768-dim vectors"""
    generator = EmbeddingGenerator(model="microsoft/codebert-base")
    code = "def add(a, b): return a + b"

    emb = generator.generate(code)

    assert isinstance(emb, np.ndarray)
    assert emb.shape == (768,)
    assert not np.isnan(emb).any()  # No NaNs

def test_similar_functions_have_high_similarity():
    """Semantically similar code should have high cosine similarity"""
    generator = EmbeddingGenerator()

    func1 = "def calculate_sum(arr): return sum(arr)"
    func2 = "def add_values(lst): total = 0; [total := total + x for x in lst]; return total"
    func3 = "def read_file(path): return open(path).read()"  # Unrelated

    emb1 = generator.generate(func1)
    emb2 = generator.generate(func2)
    emb3 = generator.generate(func3)

    sim_12 = np.dot(emb1, emb2) / (np.linalg.norm(emb1) * np.linalg.norm(emb2))
    sim_13 = np.dot(emb1, emb3) / (np.linalg.norm(emb1) * np.linalg.norm(emb3))

    assert sim_12 > 0.7  # Similar functions: high similarity
    assert sim_13 < 0.3  # Unrelated: low similarity

def test_batch_generation_consistent_with_single():
    """Batch generation should match single-generation results"""
    generator = EmbeddingGenerator(batch_size=32)
    codes = [f"def func_{i}(): return {i}" for i in range(100)]

    batch_embs = generator.batch_generate(codes)

    for i, code in enumerate(codes):
        single_emb = generator.generate(code)
        np.testing.assert_array_almost_equal(batch_embs[i], single_emb, decimal=5)

def test_batch_throughput():
    """Measure generation speed (embeddings/sec)"""
    generator = EmbeddingGenerator(batch_size=32)
    codes = ["def foo(): pass"] * 1000

    start = time.time()
    _ = generator.batch_generate(codes)
    duration = time.time() - start

    throughput = 1000 / duration
    assert throughput > 50  # At least 50 embeddings/sec on CPU, >200 on GPU
```

#### 3.2.4 Storage Loader Tests

```python
# tests/unit/test_tigergraph_loader.py
class TestTigerGraphLoader:
    @pytest.fixture
    def loader(self, tigergraph_test_instance):
        return TigerGraphLoader(host="localhost", graph_name="test_graph")

    def test_upsert_nodes_incremental(self, loader):
        """First upsert adds nodes; second upsert updates"""
        nodes = [
            CPGNode(id="f1", name="func1", node_type="function", repo_id="repo1"),
            CPGNode(id="f2", name="func2", node_type="function", repo_id="repo1")
        ]

        loader.upsert_nodes(nodes)
        result = loader.vertex_count("Function")
        assert result == 2

        # Update one node
        nodes[0].summary = "Updated summary"
        loader.upsert_nodes([nodes[0]])
        result = loader.vertex_count("Function")
        assert result == 2  # Still 2, not duplicated

        fetched = loader.get_vertex("Function", "f1")
        assert fetched["summary"] == "Updated summary"

    def test_edge_upsert_creates_connections(self, loader):
        """Edges should connect correct vertices"""
        nodes = [
            CPGNode(id="f1", name="caller", node_type="function"),
            CPGNode(id="f2", name="callee", node_type="function")
        ]
        edges = [
            CPGEdge(source_id="f1", target_id="f2", edge_type="Calls")
        ]

        loader.upsert_nodes(nodes)
        loader.upsert_edges(edges)

        # Query: who does f1 call?
        callers = loader.query("SELECT * FROM Calls WHERE FROM.id == 'f1'")
        assert len(callers) == 1
        assert callers[0].TO.id == "f2"
```

**Similar tests for QdrantIndexer and MetadataStore**, covering:
- Upsert and search operations
- Filter correctness
- Batch operations
- Error handling (connection failures, malformed data)

---

## 4. Integration Testing

### 4.1 End-to-End Ingestion Pipeline

```python
# tests/integration/test_ingestion_pipeline.py
import pytest
from ingestion_orchestrator import IngestionOrchestrator

@pytest.mark.integration
@pytest.mark.slow
def test_full_ingestion_small_repo():
    """Test complete pipeline: parse → summarize → embed → store"""
    orchestrator = IngestionOrchestrator(
        config=IntegrationTestConfig()  # Use test databases
    )

    repo_url = "https://github.com/test-fixtures/small-python.git"
    result = orchestrator.ingest_repository(repo_url, force=True)

    # Verify all stages completed
    assert result.status == "completed"
    assert result.nodes_ingested > 0
    assert result.edges_ingested > 0
    assert result.vectors_indexed == result.nodes_ingested  # 1:1 mapping

    # Verify data in each backend
    tg_client = TigerGraphClient()
    vertex_count = tg_client.get_vertex_count("Function")
    assert vertex_count == result.nodes_ingested

    qdrant_client = QdrantClient()
    search_result = qdrant_client.search(
        collection_name="code_embeddings",
        query_vector=random_vector(768),
        limit=10
    )
    assert len(search_result) == 10

    pg_conn = psycopg2.connect(TEST_DB_DSN)
    cur = pg_conn.cursor()
    cur.execute("SELECT COUNT(*) FROM function_summaries WHERE repo_id = %s", (result.repo_id,))
    count = cur.fetchone()[0]
    assert count == result.nodes_ingested

@pytest.mark.integration
def test_incremental_update():
    """Ingestion should update only changed files"""
    orchestrator = IngestionOrchestrator()
    repo_url = "https://github.com/test-fixtures/small-python.git"

    # Initial ingestion
    result1 = orchestrator.ingest_repository(repo_url)
    count1 = result1.nodes_ingested

    # Make a change (simulate by specific commit)
    orchestrator.update_to_commit(repo_url, commit_hash="abc123")  # Known good commit

    # Check that not everything was re-ingested
    result2 = orchestrator.ingest_repository(repo_url, force=False)
    count2 = result2.nodes_ingested

    # Should have only processed changed files
    assert count2 == count1  # Same number of nodes
    assert result2.nodes_added < count2  # Only additions, not full rebuild
```

### 4.2 Query End-to-End Tests

```python
# tests/integration/test_query_orchestrator.py
@pytest.mark.integration
def test_hybrid_query_returns_relevant_results():
    """Query should retrieve relevant code via combined graph+vector search"""
    # Precondition: repo already ingested
    client = QueryAPIClient(base_url=TEST_API_URL)

    response = client.post("/query", json={
        "repo_id": "test-repo-uuid",
        "query_type": "hybrid",
        "query": "user authentication token validation",
        "top_k": 10
    })

    assert response.status_code == 200
    results = response.json()["results"]

    # Should return functions related to authentication
    func_names = [r["name"] for r in results]
    assert any("auth" in name.lower() or "token" in name.lower() for name in func_names)

    # Should have scores
    for r in results:
        assert "score" in r
        assert 0 <= r["score"] <= 1

    # Should not return unrelated functions (e.g., math utils)
    assert not all("math" in name.lower() for name in func_names)

@pytest.mark.integration
def test_graph_query_traverses_call_chain():
    """Graph query should find functions in call chain"""
    client = QueryAPIClient()

    response = client.post("/query", json={
        "repo_id": "test-repo-uuid",
        "query_type": "graph",
        "graph_query": {
            "seed_function": "authenticate_user",
            "depth": 2,
            "direction": "calls"
        }
    })

    results = response.json()["results"]
    result_names = [r["name"] for r in results]

    # Should include functions called by authenticate_user
    assert "verify_token" in result_names or "check_password" in result_names

@pytest.mark.integration
def test_query_cache_avoids_backend_call():
    """Identical queries within TTL should hit cache"""
    client = QueryAPIClient()
    query = {"repo_id": "test", "query_type": "vector", "query": "test"}

    # First query: cache miss
    resp1 = client.post("/query", json=query)
    assert resp1.json()["cache_hit"] == False

    # Second query: cache hit (no backend latency)
    resp2 = client.post("/query", json=query)
    assert resp2.json()["cache_hit"] == True

    # Results should be identical
    assert resp1.json()["results"] == resp2.json()["results"]
```

---

## 5. Performance Benchmarking

### 5.1 Benchmark Suites

**Suite 1: Ingestion Throughput**
```python
# tests/performance/test_ingestion_throughput.py
def benchmark_ingestion_rate():
    """
    Measure LOC processed per second.
    Target: >5K LOC/sec on 8-core CPU, >20K LOC/sec with parallelism
    """
    orch = IngestionOrchestrator()
    test_repos = [
        "tests/fixtures/large-django",  # 50K LOC
        "tests/fixtures/medium-mixed",   # 5K LOC
        "tests/fixtures/large-monorepo-subset"  # 500K LOC
    ]

    for repo in test_repos:
        start = time.time()
        result = orch.ingest_repository(repo, force=True)
        duration = time.time() - start

        loc = count_loc(repo)
        throughput = loc / duration

        print(f"{repo}: {throughput:.0f} LOC/sec")
        assert throughput > 5000, f"Throughput {throughput} below target 5K"
```

**Suite 2: Query Latency**
```python
# tests/performance/test_query_latency.py
def benchmark_query_latency_p99():
    """
    Measure P99 latency for each query type.
    Targets:
      - Graph: P99 < 500ms
      - Vector: P99 < 100ms
      - Hybrid: P99 < 400ms
    """
    client = QueryAPIClient()
    queries = load_benchmark_queries()  # 1000 representative queries

    latencies = defaultdict(list)

    for q in queries:
        start = time.time()
        resp = client.post("/query", json=q)
        latency = (time.time() - start) * 1000  # ms
        latencies[q["query_type"]].append(latency)

    for qtype, times in latencies.items():
        p99 = np.percentile(times, 99)
        print(f"{qtype}: P99 = {p99:.1f}ms")

        if qtype == "graph":
            assert p99 < 500, f"Graph P99 {p99} exceeds 500ms"
        elif qtype == "vector":
            assert p99 < 100, f"Vector P99 {p99} exceeds 100ms"
        elif qtype == "hybrid":
            assert p99 < 400, f"Hybrid P99 {p99} exceeds 400ms"
```

**Suite 3: Concurrent Load**
```python
def test_concurrent_query_load():
    """
    System should handle 100 concurrent queries with <5% error rate.
    """
    client = QueryAPIClient()
    query = load_benchmark_queries()[0]  # Representative

    async def worker():
        resp = client.post("/query", json=query)
        return resp.status_code

    # Use asyncio to run 100 concurrent requests
    async def main():
        tasks = [worker() for _ in range(100)]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        success_count = sum(1 for r in results if r == 200)
        error_rate = 1 - (success_count / 100)
        assert error_rate < 0.05, f"Error rate {error_rate:.1%} exceeds 5%"

    asyncio.run(main())
```

---

## 6. Correctness Validation

### 6.1 CPG Correctness Checks

```python
def validate_cpg_against_source(source_code: str, cpg: RepositoryCPG):
    """
    Verify CPG accurately represents source code:
    - Every function/class in code has corresponding node
    - Every import statement has Imports edge
    - Every function call has Calls edge (if within repository)
    - Node line numbers match source
    """
    # Parse source separately with AST to get ground truth
    ast = ast.parse(source_code)

    # Check all top-level functions
    for node in ast.body:
        if isinstance(node, ast.FunctionDef):
            cpg_func_nodes = [n for n in cpg.nodes
                            if n.node_type == "function" and n.name == node.name]
            assert len(cpg_func_nodes) == 1, f"Function {node.name} missing or duplicated"

            # Check line numbers
            assert cpg_func_nodes[0].start_line == node.lineno

    # Check imports
    imports_in_source = [(n.module, [alias.name for alias in n.names])
                         for n in ast.body if isinstance(n, ast.Import)]
    imports_in_cpg = [(e.source_file, e.target_file)
                      for e in cpg.edges if e.edge_type == "Imports"]

    # Should have corresponding Imports edges
    for module, names in imports_in_source:
        assert any(module in edge[0] or module in edge[1] for edge in imports_in_cpg)

def validate_cpg_completeness(cpg: RepositoryCPG):
    """
    Check that CPG is connected and has no orphan nodes.
    """
    # Build adjacency map
    graph = defaultdict(set)
    for edge in cpg.edges:
        graph[edge.source_id].add(edge.target_id)
        if edge.edge_type == "UNDIRECTED":
            graph[edge.target_id].add(edge.source_id)

    # Find connected components
    visited = set()
    components = []

    for node in cpg.nodes:
        if node.id not in visited:
            comp = []
            stack = [node.id]
            while stack:
                nid = stack.pop()
                if nid not in visited:
                    visited.add(nid)
                    comp.append(nid)
                    stack.extend(graph.get(nid, []))
            components.append(comp)

    # There should be mostly one giant component (with maybe isolated test files)
    largest = max(components, key=len)
    largest_ratio = len(largest) / len(cpg.nodes)

    assert largest_ratio > 0.95, f"CPG too fragmented: largest component {largest_ratio:.1%}"
```

### 6.2 Summary Quality Evaluation

**Automatic metrics** (BLEU, ROUGE against reference summaries):
```python
def evaluate_summary_quality(generated_summaries: List[str],
                            reference_summaries: List[str]) -> Dict:
    """
    Compute automatic quality metrics.
    Note: Reference summaries come from human annotations (we need to create golden dataset).
    """
    from rouge import Rouge
    from nltk.translate.bleu_score import corpus_bleu

    rouge = Rouge()

    rouge_scores = rouge.get_scores(generated_summaries, reference_summaries)
    avg_rouge = {
        "rouge-1": np.mean([r["rouge-1"]["f"] for r in rouge_scores]),
        "rouge-2": np.mean([r["rouge-2"]["f"] for r in rouge_scores]),
        "rouge-l": np.mean([r["rouge-l"]["f"] for r in rouge_scores])
    }

    # BLEU (tokenized)
    gen_tokens = [s.split() for s in generated_summaries]
    ref_tokens = [[s.split()] for s in reference_summaries]  # list of references
    bleu_score = corpus_bleu(ref_tokens, gen_tokens)

    return {
        "rouge": avg_rouge,
        "bleu": bleu_score,
        "num_samples": len(generated_summaries)
    }
```

**Human evaluation protocol** (for golden dataset creation):
- Sample 100 functions from diverse repos
- Generate summaries with quick model, deep model, and human-written reference
- Rate each on 1-5 scale: accuracy, completeness, conciseness
- Compute correlation between automatic metrics and human scores

### 6.3 Embedding Retrieval Quality

```python
def evaluate_embedding_retrieval(
    queries: List[CodeQuery],
    ground_truth: Dict[str, List[str]],  # query → relevant function IDs
    embedding_model: EmbeddingGenerator,
    k: int = 10
) -> Dict:
    """
    Evaluate embedding-based retrieval quality.
    """
    metrics = {
        "precision_at_k": [],
        "recall_at_k": [],
        "mrr": []  # Mean Reciprocal Rank
    }

    for query in queries:
        # Embed query and search
        query_emb = embedding_model.generate(query.text)
        results = qdrant.search(query_emb, top_k=k)

        # Get retrieved function IDs
        retrieved_ids = [r["node_id"] for r in results]

        # Get ground truth for this query
        relevant_ids = ground_truth[query.id]

        # Compute metrics
        hits = set(retrieved_ids) & set(relevant_ids)

        precision = len(hits) / k if k > 0 else 0
        recall = len(hits) / len(relevant_ids) if relevant_ids else 0

        # MRR: 1/rank of first relevant result
        first_relevant_rank = next((i for i, id in enumerate(retrieved_ids) if id in relevant_ids), None)
        mrr = 1.0 / (first_relevant_rank + 1) if first_relevant_rank is not None else 0

        metrics["precision_at_k"].append(precision)
        metrics["recall_at_k"].append(recall)
        metrics["mrr"].append(mrr)

    return {
        "map@k": np.mean(metrics["precision_at_k"]),  # Mean Average Precision
        "mar@k": np.mean(metrics["recall_at_k"]),    # Mean Average Recall
        "mrr": np.mean(metrics["mrr"])
    }
```

**Target retrieval quality**:
- MRR > 0.7 for function-level search
- Recall@10 > 0.8
- Precision@10 > 0.6

---

## 7. Golden Datasets & Regression Testing

### 7.1 Golden Dataset Specification

**Golden datasets** are immutable snapshots of:
- CPG structure (nodes + edges) for fixture repos
- Generated summaries for all functions in fixture repos
- Embedding vectors for all nodes (checksummed)
- Query results for a fixed set of benchmark queries

**Storage**: `tests/golden/` with versioned subdirectories:
```
tests/golden/
├── v1.0/
│   ├── fixtures/
│   │   ├── small-python/
│   │   │   ├── cpg.json
│   │   │   ├── summaries.json
│   │   │   └── embeddings.npy
│   ├── queries/
│   │   ├── graph_query_01_expected.json
│   │   ├── vector_query_05_expected.json
│   │   └── hybrid_query_12_expected.json
└── CURRENT -> v1.0  # Symlink to active version
```

### 7.2 Regression Test Pattern

```python
def test_cpg_against_golden():
    """CPG generation should match golden snapshot"""
    fixture = "small-python"
    cpg = generate_cpg(fixture)

    golden_cpg = load_golden(fixture, "cpg.json")

    # Compare nodes (by ID, name, type)
    assert len(cpg.nodes) == len(golden_cpg.nodes)
    for node in cpg.nodes:
        golden = next(n for n in golden_cpg.nodes if n.id == node.id)
        assert node.name == golden.name
        assert node.node_type == golden.node_type
        assert node.code_snippet == golden.code_snippet  # Exact match

    # Compare edges (same count, same pairs)
    assert len(cpg.edges) == len(golden_cpg.edges)
    cpg_edge_tuples = sorted([(e.source_id, e.target_id, e.edge_type) for e in cpg.edges])
    golden_edge_tuples = sorted([(e.source_id, e.target_id, e.edge_type) for e in golden_cpg.edges])
    assert cpg_edge_tuples == golden_edge_tuples

def test_query_results_against_golden():
    """Query results should match golden snapshots (within tolerance)"""
    query = load_benchmark_query("graph_query_01")
    result = query_orchestrator.execute(query)

    golden = load_golden_query_result("graph_query_01_expected.json")

    # Compare node IDs (order-independent for now)
    result_ids = sorted([r["node_id"] for r in result["results"]])
    golden_ids = sorted([r["node_id"] for r in golden["results"]])

    assert result_ids == golden_ids
```

**Golden dataset updates**: When intentional changes occur (e.g., new summarization prompt, improved CPG), update goldens via:
```bash
$ pytest tests/regression/ --update-golden
```
This requires code review and justification.

---

## 8. Continuous Integration Pipeline

### 8.1 GitHub Actions Workflow

```yaml
# .github/workflows/ci.yml
name: CI

on:
  push:
    branches: [main, feature/*]
  pull_request:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:15
        env:
          POSTGRES_PASSWORD: test
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
      redis:
        image: redis:7
        options: >-
          --health-cmd "redis-cli ping"
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
      tigergraph:
        # Use docker image or testcontainer
        image: tigergraph/enterprise:3.9
        # ...

    steps:
      - uses: actions/checkout@v3

      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: "3.11"

      - name: Install dependencies
        run: |
          pip install -e .[dev,test]
          pip install pytest pytest-cov pytest-xdist
          pip install pytest-benchmark

      - name: Start test infrastructure
        run: |
          docker-compose -f docker-compose.test.yml up -d
          # Wait for services to be ready
          ./scripts/wait-for-services.sh

      - name: Unit tests
        run: |
          pytest tests/unit/ -v --cov=src --cov-report=xml --cov-fail-under=90

      - name: Integration tests
        run: |
          pytest tests/integration/ -v --tb=short
        env:
          TEST_DB_DSN: postgresql://test:test@localhost:5432/test

      - name: Performance benchmarks
        run: |
          pytest tests/performance/ --benchmark-only --benchmark-storage=./benchmarks.json

      - name: Check for performance regression
        run: |
          python scripts/check_regression.py --baseline=benchmarks-baseline.json --current=benchmarks.json

      - name: Upload coverage
        uses: codecov/codecov-action@v3
        with:
          file: ./coverage.xml

      - name: Upload test results
        if: always()
        uses: actions/upload-artifact@v3
        with:
          name: test-results
          path: |
            test-results/
            coverage.xml
            benchmarks.json
```

---

## 9. Quality Gates

### 9.1 Pre-merge Gates

**Must pass before PR merge**:
- ✅ All unit tests pass (100%)
- ✅ Integration tests pass (3 retries allowed)
- ✅ Code coverage >= 90% (statements), >= 85% (branches)
- ✅ No linter errors (black, flake8, mypy)
- ✅ Performance benchmarks within 10% of baseline (P50 latency)
- ✅ No secrets detected (truffleHog, gitleaks)
- ✅ Dependencies scanned for vulnerabilities (snyk, bandit)

### 9.2 Post-merge Gates

**Automatic checks after deploy to staging**:
- ✅ Smoke tests pass (canary queries)
- ✅ Error rate < 0.1% over 1 hour
- ✅ P99 latency within SLA (graph <500ms, vector <100ms)
- ✅ Cache hit rate > 30%
- ✅ Cost per 1000 queries < $1

### 9.3 Release Gates

**Before production release**:
- ✅ Full benchmark suite run on production-like hardware
- ✅ Long-running stability test (24h continuous query load)
- ✅ Data corruption check: checksum CPG nodes and edges
- ✅ Backup/restore drill successful
- ✅ All alerts tested (send test notifications)

---

## 10. Monitoring & Alerting

### 10.1 Key Metrics Dashboard (Grafana)

**Panels**:
- Query rate by type (RPS)
- P50/P99 latency by query type
- Error rate percentage
- Cache hit rate
- Ingestion throughput (LOC/sec)
- Daily API cost accumulation
- Backend health status (TigerGraph, Qdrant, Postgres connectivity)

### 10.2 Alert Rules (Prometheus)

```yaml
groups:
  - name: code_ingest_alerts
    rules:
      - alert: HighQueryLatency
        expr: histogram_quantile(0.99, rate(code_ingest_query_duration_seconds_bucket[5m])) by (query_type) > 500
        for: 2m
        labels:
          severity: critical
        annotations:
          summary: "P99 latency high for {{ $labels.query_type }}"
          description: "Latency {{ $value }}ms exceeds threshold 500ms"

      - alert: HighErrorRate
        expr: rate(code_ingest_queries_total{status=~"5.."}[5m]) / rate(code_ingest_queries_total[5m]) > 0.01
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "Error rate > 1%"

      - alert: LowCacheHitRate
        expr: rate(code_ingest_cache_hits_total[5m]) / (rate(code_ingest_cache_hits_total[5m]) + rate(code_ingest_cache_misses_total[5m])) < 0.2
        for: 10m
        labels:
          severity: warning
        annotations:
          summary: "Cache hit rate below 20%"

      - alert: BudgetExceeded
        expr: code_ingest_api_costs_total > 200
        for: 1h
        labels:
          severity: critical
        annotations:
          summary: "API costs exceeded $200"
```

---

## 11. Property-Based Testing (Hypothesis)

For complex input transformations, use generative testing:

```python
from hypothesis import given, strategies as st

@given(st.text(min_size=1, max_size=10000))
def test_cpg_builder_never_crashes_on_arbitrary_python(code: str):
    """CPG builder should not crash on any valid Python code"""
    try:
        # If code parses as valid Python, CPG should succeed
        ast.parse(code)
        builder = CPGBuilder()
        nodes, edges = builder.process_string(code, language="python")
        assert isinstance(nodes, list)
        assert isinstance(edges, list)
    except SyntaxError:
        # Invalid syntax → ParseError expected
        with pytest.raises(ParseError):
            builder.process_string(code, language="python")
    except MemoryError:
        pytest.skip("Out of memory for large input")

@given(st.lists(st.integers(min_value=1, max_value=100), min_size=1, max_size=50))
def test_summary_length_bounded(node_counts: List[int]):
    """Summary tokens should be bounded by input size"""
    code = generate_test_code_with_functions(node_counts)
    summary = summarizer.summarize(code)
    tokens = len(summary.split())
    # Summary should never exceed 10% of input tokens
    input_tokens = len(code.split())
    assert tokens < input_tokens * 0.1
```

---

## 12. Test Environment & CI/CD

### 12.1 Docker Images for Testing

```dockerfile
# Dockerfile.test
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt

# Copy source
COPY src/ ./src/
COPY tests/ ./tests/
COPY scripts/ ./scripts/

# Default command runs tests
CMD ["pytest", "tests/"]
```

### 12.2 Test Data Management

- Large fixtures (>100MB) stored in S3 compatible storage
- CI downloads and caches in GitHub Actions cache
- Local testing uses symlinks to avoid duplication

---

## 13. Next Steps & Open Questions

- Implement fuzz testing for CPG builder (arbitrary malformed code)?
- Add snapshot testing for query results (similar to Jest snapshots)?
- Create golden dataset for large monorepo (need to curate manually)?
- Implement performance baselines tracking over time (Grafana persistent storage)?

---

**Status**: Ready for implementation after design approval.
