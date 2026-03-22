# Evaluation & Benchmarking Strategy

*Version: 1.0 | Date: 2026-03-21 | Authors: Research Evaluator*

---

## 1. Overview

This document outlines a rigorous, research-grade evaluation methodology to demonstrate that our code ingestion system beats the state-of-the-art (SOTA) as of March 2026. The evaluation design follows best practices from academia and industry: controlled experiments, statistical significance testing, reproducibility guarantees, and comprehensive benchmarking across multiple dimensions.

**Primary research questions**:
1. Does our RMG-based architecture improve bug localization accuracy over Meta-RAG?
2. Does the IPM reduce cost/latency compared to fixed ingestion strategies?
3. How does the system scale to large monorepos (>1M LOC)?
4. What is the impact of each pillar (RMG, IPM, Multi-agent) in ablation studies?

---

## 2. Benchmark Suite

### 2.1 Standard Benchmarks

#### **SWE-Bench+** (Primary benchmark)

**Description**: The gold standard for repository-level code agents. SWE-Bench+ is a refined, leakage-free version with post-training issues from real GitHub repos.

**Format**:
- Each instance: `{repo, base_commit, problem_statement, test_patch, pass_rate_any, pass_rate_verified}`
- Task: Apply a patch that passes all tests
- Evaluation: Run tests, check for pass

**Our adaptation**:
- We don't generate patches directly; we evaluate **retrieval quality** as an intermediate metric:
  - Given the problem statement, retrieve relevant files/functions
  - Compare retrieved set against ground truth files modified in the PR
  - Metrics: file-level localization accuracy, function-level localization accuracy

**Dataset split**:
- Training (IPM offline RL): SWE-Bench+ train subset (~2K instances)
- Validation (IPM tuning): SWE-Bench+ dev subset (~500 instances)
- Test (final evaluation): SWE-Bench+ test subset (~500 instances)

**Expected baselines** (from literature):
- Meta-RAG: 84.67% file-level, 53.0% function-level localization
- Repoformer: Not reported on SWE-Bench+ but ~40% file-level on RepoEval

#### **RepoEval** (Cross-file reasoning)

**Description**: Repository-level code completion tasks requiring cross-file context.

**Task format**:
- For each function, mask its body and ask model to complete
- Context: repository-wide retrieval of relevant code
- Evaluation: Exact match of function body (token-level accuracy)

**Our use**: Evaluate whether our retrieval improves completion accuracy over baselines.

**Metrics**:
- Edit Similarity (ES), Exact Match (EM), Function-level accuracy

**Baselines**:
- Repoformer: 21.3% EM (reported)
- Selective retrieval baseline: ~15%

#### **CrossCodeEval** & **CrossCodeLongEval**

Multi-file code completion with long contexts. CrossCodeLongEval has average context length >10K tokens.

**Use case**: Test system's ability to handle long-horizon dependencies without context window exhaustion.

---

### 2.2 Custom Benchmarks

#### **Long-Horizon Multi-PR Refactor Benchmark**

**Motivation**: Current benchmarks evaluate single-patch tasks. Real-world work involves multi-step refactors spanning days/weeks.

**Design**:
- Create synthetic refactor tasks requiring 5-20 sequential patches:
  1. Extract interface from existing classes
  2. Implement new backend for that interface
  3. Migrate all callers to use the interface
  4. Update tests
  5. Remove old implementation
- Use real repositories with documented refactor history (e.g., Django migration from Old Auth to New Auth)
- Track state drift: does retrieval remain accurate after each patch?

**Metrics**:
- Step success rate (each patch passes tests)
- Cumulative success (final state correct)
- Number of human interventions needed
- State drift: divergence between retrieved context and actual code

#### **Large Monorepo Benchmark**

**Goal**: Demonstrate scalability to Chromium/Android-scale repos.

**Data sources**:
- Chromium开源版 (~20M LOC)
- Android Open Source Project (~15M LOC)
- Microsoft TypeScript compiler (~500K LOC)
- Facebook's React + related repos (~1M LOC)

**Tasks**:
- Bug localization: "find where XSS vulnerability could occur"
- Impact analysis: "what breaks if we change API signature Y"
- Code search: "find all implementations of pattern Z"

**Metrics**:
- Query latency (must stay under SLAs at scale)
- Retrieval quality (same as SWE-Bench)
- Ingestion time for full repo
- Storage footprint

---

### 2.3 SOTA Baselines

We benchmark against:

| Baseline | Implementation | Expected Performance |
|----------|---------------|---------------------|
| **Meta-RAG** | Reimplement based on paper | 84.67% file-loc, 53.0% func-loc on SWE-Bench+ |
| **Repoformer** | Official code if released; reimplement if not | ~40% file-loc on RepoEval |
| **Hybrid Search (2025)** | BM25 + embeddings hybrid | ~75% Success@10 on CodeSearchNet |
| **Claude Code Baseline** | Current Claude Code behavior (reverse-engineered) | Unknown - we'll estimate from public reports |
| **GraphCodeBERT** | CodeBERT + data flow edges | 72% MRR on CodeSearchNet |

**Evaluation protocol**:
- Run all baselines on same hardware (or published numbers if reproducible)
- Use identical test sets
- Paired significance tests (McNemar's test for accuracy)

---

## 3. Evaluation Metrics

### 3.1 Primary Metrics (Accuracy)

**1. File-level Bug Localization Accuracy (F1)**:
- Ground truth: files modified in the PR that fixes the bug
- Our system retrieves top-K files; consider hit if any ground truth file in top-K
- Compute precision, recall, F1 @ K=5, 10, 20

**2. Function-level Bug Localization Accuracy**:
- More granular: specific functions
- Same as above but at function granularity
- Harder: need function-level ground truth

**3. Patch Correctness (Pass@k)**:
- If we generate patches (future), evaluate with unit tests
- Pass@1, Pass@5, Pass@10 (any of k candidate patches passes all tests)
- SWE-Bench standard metric

**4. Retrieval Quality**:
- **MRR (Mean Reciprocal Rank)**: average of 1/rank_of_first_relevant
- **Recall@K**: fraction of queries where relevant item in top-K
- **MAP@K**: Mean Average Precision at K

### 3.2 Secondary Metrics (Efficiency)

**5. Latency**:
- Query end-to-end latency (ms)
- Breakdown: cache lookup, IPM, graph query, vector search, fusion
- P50, P90, P99

**6. Token Efficiency**:
- Tokens used per task (summaries + retrieval context)
- Compare against baseline (Meta-RAG): our summaries might be smaller

**7. API Cost**:
- Claude Haiku tokens used for deep summaries (USD)
- Embedding model inference cost (if commercial)
- Total cost per successful task

**8. Ingestion Time**:
- Time to fully ingest a repository (from git clone to ready)
- Break down by stage: parse, summarize, embed, load
- Target: 1 hour for 100K LOC, 10 hours for 1M LOC

### 3.3 Long-Horizon Metrics

**9. State Drift**:
- After N patches applied, retrieval accuracy degradation
- Measure: F1 score on localization tasks after each patch
- Baseline (static ingestion) should drift more; our RMG should maintain accuracy

**10. Human Intervention Frequency**:
- In human evaluation, count how many times user needed to override/correct the agent
- Lower is better

**11. Multi-step Success Rate**:
- For multi-PR tasks: overall success rate (all patches correct)
- vs. per-step success rate

### 3.4 Infrastructure Metrics

**12. Storage Footprint**:
- Graph storage (TigerGraph): GB per 1K LOC
- Vector storage (Qdrant): GB per 1K LOC
- Metadata (PostgreSQL): GB per 1K LOC

**13. Query Throughput**:
- Queries per second sustained
- Concurrency handling

---

## 4. Experiment Design

### 4.1 Ablation Study

To demonstrate each pillar's contribution:

| System Configuration | Components |
|---------------------|------------|
| **Baseline** | Meta-RAG style: file summaries + hybrid search |
| **+RMG** | Add graph-based retrieval (TigerGraph) |
| **+IPM** | Add ingestion policy model on top of RMG |
| **Full System** | RMG + IPM + Multi-agent (Cartographer/Scout) |
| **Multi-agent Only** | Multi-agent without RMG (flat summaries) |

**Evaluation**: Run all configurations on SWE-Bench+ test set. Statistical significance testing between pairs.

### 4.2 Controlled Variables

- **Hardware**: Fixed instance type (e.g., AWS c5.2xlarge for orchestrator, separate TigerGraph instance)
- **Software versions**: Pin all dependencies (TigerGraph 3.9, Qdrant 1.7, CodeBERT-base)
- **Random seeds**: All stochastic processes (embedding fine-tuning, sampling) use fixed seed
- **Dataset split**: Fixed train/val/test splits; never mix
- **Time of day**: Batch jobs run at same time to avoid cloud resource variability

### 4.3 Statistical Significance

**Sample size calculation**:
- For accuracy comparison, assume baseline F1 = 0.51 (Meta-RAG replication)
- Target improvement: +10% relative (to 0.56)
- Power: 0.8, alpha: 0.05 (two-tailed)
- Required samples: ~400-500 instances (SWE-Bench+ test set has ~500)

**Tests**:
- **McNemar's test** for paired categorical outcomes (correct/incorrect)
- **Bootstrap confidence intervals** for F1, MRR
- **Paired t-test** for continuous metrics (latency, token count)

**Reporting**:
- Mean ± std dev
- 95% CI
- p-values (adjusted for multiple comparisons with Bonferroni)

---

## 5. Evaluation Infrastructure

### 5.1 Automated Evaluation Pipeline

```
┌─────────────────────────────────────────────────────────────┐
│                   Evaluation Scheduler                      │
│  - Fetches benchmark tasks (SWE-Bench+ instances)          │
│  - Clones required repos to correct commits                │
│  - Triggers ingestion if not fresh                         │
└─────────────────────────────┬───────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                 System Under Test (SUT)                    │
│  - Our ingestion system via API                            │
│  - Baselines via their APIs or direct invocation           │
└─────────────────────────────┬───────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                  Result Collector                          │
│  - Captures retrieved file/function lists                  │
│  - Records latency, token counts, costs                    │
│  - Stores in PostgreSQL results table                      │
└─────────────────────────────┬───────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                  Scorer & Analyzer                         │
│  - Compares retrievals to ground truth                     │
│  - Computes metrics (F1, MRR, latency)                     │
│  - Statistical tests                                       │
└─────────────────────────────┬───────────────────────────────┘
                              │
                              ▼
                    ┌──────────────────┐
                    │   Report Gen     │
                    │ - LaTeX tables   │
                    │ - Plots (matplotlib)│
                    │ - Summary JSON   │
                    └──────────────────┘
```

**Implementation**: Python orchestrator using Celery for task queue.

### 5.2 Result Schema

```sql
CREATE TABLE evaluation_results (
    id SERIAL PRIMARY KEY,
    benchmark_name VARCHAR(100),
    instance_id VARCHAR(200),  -- e.g., SWE-Bench instance ID
    system_name VARCHAR(100),  -- "ours-full", "meta-rag", "baseline"
    config JSONB,              -- configuration used
    metrics JSONB,             -- {"f1_file": 0.56, "mrr": 0.72, ...}
    latency_ms INT,
    tokens_used INT,
    cost_usd DECIMAL(10,4),
    ground_truth JSONB,        -- list of file/function IDs that should have been retrieved
    retrieval_results JSONB,   -- list of {node_id, score, rank}
    timestamp TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_eval_benchmark ON evaluation_results(benchmark_name);
CREATE INDEX idx_eval_system ON evaluation_results(system_name);
CREATE INDEX idx_eval_timestamp ON evaluation_results(timestamp);
```

### 5.3 Reproducibility

**Containers**: All experiments run in Docker containers with pinned versions.

```dockerfile
# evaluation/Dockerfile
FROM python:3.11-slim
COPY requirements.txt .
RUN pip install -r requirements.txt --no-cache-dir
COPY evaluation/ /eval/
WORKDIR /eval
CMD ["python", "run_evaluation.py"]
```

**Manifest**: `experiments/manifest.json` records:
- Git commit hash of code evaluated
- Container image digest
- System configuration JSON
- Dataset version and split

**Artifact storage**: Store all outputs (retrieval results, logs) in S3 bucket with experiment ID for future reanalysis.

---

## 6. Benchmark Implementation Details

### 6.1 SWE-Bench+ Retriever Evaluation Script

```python
# evaluation/swebench_retrieval.py
import datasets
from datasets import load_dataset

def evaluate_on_swebench(system, split="test", max_instances=500):
    """
    Evaluate retrieval component on SWE-Bench+ instances.
    """
    # Load dataset
    dataset = load_dataset("princeton-nlp/SWE-bench-plus", split=split)
    if max_instances:
        dataset = dataset.select(range(min(max_instances, len(dataset))))

    results = []

    for instance in tqdm(dataset, desc="Evaluating"):
        repo = instance["repo"]
        base_commit = instance["base_commit"]
        problem_statement = instance["problem_statement"]

        # Ensure repo is ingested at base_commit
        repo_id = ensure_ingested(repo, base_commit)

        # Query system for relevant files
        retrieved = system.retrieve(
            repo_id=repo_id,
            query=problem_statement,
            top_k=20
        )

        # Ground truth: files modified in the patch
        gt_files = extract_files_from_patch(instance["patch"])

        # Compute metrics
        retrieved_files = [r["file_path"] for r in retrieved]
        hit = any(f in gt_files for f in retrieved_files)

        result = {
            "instance_id": instance["instance_id"],
            "repo": repo,
            "retrieved_files": retrieved_files,
            "ground_truth_files": gt_files,
            "hit@20": hit,
            "reciprocal_rank": compute_reciprocal_rank(retrieved_files, gt_files)
        }
        results.append(result)

    # Aggregate
    hit_rate = np.mean([r["hit@20"] for r in results])
    mrr = np.mean([r["reciprocal_rank"] for r in results])

    return {
        "hit@20": hit_rate,
        "mrr": mrr,
        "n_instances": len(results)
    }

def evaluate_ours_vs_baselines():
    systems = {
        "ours-full": OurSystem(config="full"),
        "meta-rag": MetaRAGBaseline(),
        "repoformer": RepoformerBaseline(),
        "graph-only": OurSystem(config="rmg_only"),
        "vector-only": OurSystem(config="vector_only"),
    }

    all_results = {}
    for name, system in systems.items():
        metrics = evaluate_on_swebench(system, max_instances=500)
        all_results[name] = metrics
        print(f"{name}: hit@20={metrics['hit@20']:.3f}, mrr={metrics['mrr']:.3f}")

    return all_results
```

### 6.2 RepoEval Integration

```python
# evaluation/repoeval.py
def evaluate_repoeval_completion(system):
    """
    RepoEval format: predict function body given context + signature.
    We evaluate whether retrieved context helps completion.
    """
    from transformers import AutoModelForCausalLM, AutoTokenizer

    # Load code model (e.g., CodeLlama-7B)
    model = AutoModelForCausalLM.from_pretrained("codellama/CodeLlama-7b-hf")
    tokenizer = AutoTokenizer.from_pretrained("codellama/CodeLlama-7b-hf")

    dataset = load_dataset("microsoft/RepoEval", split="test")

    correct = 0
    total = 0

    for item in tqdm(dataset):
        repo = item["repo"]
        func_signature = item["context"]  # preceding context + function signature

        # Use our system to retrieve relevant code from repo
        retrieved_context = system.retrieve(
            repo_id=ensure_ingested(repo),
            query=func_signature,
            top_k=5
        )

        # Construct prompt: retrieved context + func_signature + completion
        prompt = build_prompt(retrieved_context, func_signature)

        # Generate completion
        completion = generate_completion(model, tokenizer, prompt)

        # Compare to ground truth
        ground_truth = item["original_function"]
        if normalize_code(completion) == normalize_code(ground_truth):
            correct += 1
        total += 1

    return {"exact_match": correct / total, "n": total}
```

---

## 7. Statistical Analysis

### 7.1 Significance Testing

For each metric comparison between systems:

```python
import scipy.stats as stats

def paired_mcnemar_test(results_A, results_B):
    """
    McNemar's test for paired nominal data (correct/incorrect).
    Appropriate for comparing two systems on same test set.
    """
    n_A_only = 0  # A correct, B incorrect
    n_B_only = 0  # B correct, A incorrect
    n_both = 0    # Both correct
    n_neither = 0 # Both incorrect

    for a_correct, b_correct in zip(results_A, results_B):
        if a_correct and b_correct:
            n_both += 1
        elif a_correct and not b_correct:
            n_A_only += 1
        elif not a_correct and b_correct:
            n_B_only += 1
        else:
            n_neither += 1

    # McNemar statistic
    statistic = (abs(n_A_only - n_B_only) - 1) ** 2 / (n_A_only + n_B_only)
    p_value = 1 - stats.chi2.cdf(statistic, df=1)

    return {
        "statistic": statistic,
        "p_value": p_value,
        "n_A_only": n_A_only,
        "n_B_only": n_B_only,
        "n_both": n_both,
        "n_neither": n_neither
    }

# Example: Compare our full system vs Meta-RAG
test_results = load_test_set_results()
ours = test_results["ours-full"]
meta_rag = test_results["meta-rag"]

test = paired_mcnemar_test(ours["correct_flags"], meta_rag["correct_flags"])

if test["p_value"] < 0.05:
    print("Significant difference (p < 0.05)")
    if test["n_A_only"] > test["n_B_only"]:
        print("Our system outperforms Meta-RAG")
else:
    print("No significant difference")
```

### 7.2 Bootstrap Confidence Intervals

```python
def bootstrap_mean_ci(values, n_bootstrap=10000, alpha=0.05):
    """
    Non-parametric confidence interval via bootstrapping.
    """
    bootstrap_means = []
    n = len(values)

    for _ in range(n_bootstrap):
        sample = np.random.choice(values, size=n, replace=True)
        bootstrap_means.append(np.mean(sample))

    lower = np.percentile(bootstrap_means, 100 * alpha / 2)
    upper = np.percentile(bootstrap_means, 100 * (1 - alpha / 2))

    return np.mean(values), (lower, upper)

# Example: 95% CI for F1 score
f1_scores = [instance["f1"] for instance in results]
mean_f1, (ci_lower, ci_upper) = bootstrap_mean_ci(f1_scores)
print(f"F1 = {mean_f1:.3f} (95% CI: [{ci_lower:.3f}, {ci_upper:.3f}])")
```

---

## 8. Evaluation Dashboard

**Technology**: Grafana + PostgreSQL backend

**Panels**:
- **Accuracy comparison bar chart**: F1 @ K for all systems
- **Latency timeline**: P50/P99 over time (baseline vs our system)
- **Cost tracker**: Daily API spend per system
- **Ablation impact**: Radar chart showing contribution of each pillar
- **Per-repo performance**: Heatmap of which repos we beat baseline on

**SQL queries for dashboard**:
```sql
-- Mean F1 by system
SELECT system_name, AVG((metrics->>'f1_file')::float) as avg_f1_file
FROM evaluation_results
WHERE benchmark_name = 'swebench_plus'
GROUP BY system_name;

-- Latency distribution
SELECT query_type,
       percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms) as p50,
       percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms) as p99
FROM query_routing_log
WHERE timestamp > NOW() - INTERVAL '7 days'
GROUP BY query_type;
```

---

## 9. Reproducibility Checklist

To enable independent verification:

- **[ ]** All experiment code versioned and tagged
- **[ ]** Docker images published to registry with digest hashes
- **[ ]** Dataset versions and splits documented
- **[ ]** Random seeds configurable and recorded in manifest
- **[ ]** Evaluation scripts accept same arguments as paper
- **[ ]** Raw results + analysis scripts publicly released (GitHub + S3)
- **[ ]** Instructions for replicating environment (conda/pip lock file)

---

## 10. Reporting & Publication

### 10.1 Paper Structure (Target: Workshop or Conference)

1. **Abstract**: 200 words summarizing contributions and key results
2. **Introduction**: Problem, motivation, claim of SOTA beating
3. **Related Work**: Meta-RAG, Repoformer, code graph research
4. **Methodology**: RMG, IPM, Multi-agent architecture
5. **Experiments**:
   - Benchmarks (SWE-Bench+, RepoEval, custom)
   - Baselines
   - Ablation studies
   - Statistical analysis
6. **Results**: Tables and plots with significance markers
7. **Discussion**: Why our approach works, limitations
8. **Conclusion**: Summary and future work

### 10.2 Artifact Evaluation

Target artifact badges:
- **Available**: Code and data publicly accessible
- **Functional**: Artifact can be run to reproduce key results
- **Reproducible**: Scripts produce same numbers as paper

**Artifact contents**:
- `code/`: Evaluation scripts, system implementation
- `data/`: Test set definitions (not full SWE-Bench to avoid redistribution issues)
- `docker/`: Dockerfiles for reproducible environment
- `experiments/`: Precomputed results and analysis notebooks
- `README.md`: Step-by-step reproduction guide

---

## 11. Budget Considerations for Evaluation

With $250 budget:

- **Claude Haiku API**: ~$0.25 per 1M tokens. Budget $100 for summarization across test repos.
- **Cloud compute**: Use free tiers for test repos; large monorepo evaluation may need temporary paid resources (~$50)
- **Storage**: S3 for results (cheap, <$10)
- **Total**: $160 allocated, leaving buffer

**Cost optimization**:
- Cache all summarization results
- Reuse ingested repos across experiments
- Use open-source embeddings (no cost)
- Run batch evaluations to minimize API calls

---

## 12. Timeline for Evaluation

| Week | Milestone |
|------|-----------|
| 1-2 | Set up evaluation framework (dataset loaders, result storage) |
| 3-4 | Run baseline systems (Meta-RAG reproduction) |
| 5-6 | Evaluate our system on SWE-Bench+ |
| 7-8 | Ablation studies + statistical analysis |
| 9-10 | Large monorepo scaling experiments |
| 11-12 | Long-horizon benchmark development |
| 13-14 | Dashboard + report generation |

---

## 13. Next Steps & Open Questions

- Do we have permission to redistribute SWE-Bench+ test instances in our results?
- Should we create our own small benchmark for daily regression testing?
- How to handle baselines that are not open-source (Claude Code, Gemini)?
- Should we evaluate on human-written tasks in addition to automated benchmarks?

---

**Status**: Ready for implementation after design approval.
