# Progress Dashboard

Real-time monitoring dashboard for the autonomous code ingestion system build.

## Quick Start

```bash
# From project root
python scripts/progress_dashboard.py

# Or with custom refresh interval (seconds)
python scripts/progress_dashboard.py --refresh 10
```

## What It Shows

### 1. **Overall Progress**
- Elapsed time since build started
- Total Python files created
- Overall completion percentage
- Estimated time remaining

### 2. **Phase Progress** (9 phases)
Each phase shows a progress bar with completion %:
- Phase 1: Foundation (Poetry, CI, logging, metrics)
- Phase 2.1-2.2: CPG Builder & Cross-File Edges
- Phase 2.3-2.7: Summarization & Embeddings
- Phase 3: Storage Integration (PostgreSQL, TigerGraph/Neo4j, Qdrant)
- Phase 4: Query & Orchestration (API, IPM, Router)
- Phase 5: Tool Adapters (Claude Code, Gemini)
- Phase 6: Testing & Evaluation (coverage, benchmarks, SWE-Bench+)
- Phase 7-8: Deployment & Production (K8s, CI/CD, monitoring, multi-agent)

Completion is calculated by checking expected files for each phase.

### 3. **Agent Status**
All 8 agents with their current state:
- ● Working: Recent commit detected
- ✓ Complete: Phase files all present
- ⏳ Waiting/Planning: Not yet started or planning phase

Shows which phase each agent is responsible for.

### 4. **Recent Commits**
Last 5 commits from git log, showing agent activity.

### 5. **Upcoming Milestones**
Timeline of expected milestones based on typical build duration:
- +5m: Foundation complete
- +20m: CPG builder ready
- +45m: Summarization & embeddings
- ... etc.

---

## How It Works

The dashboard polls every 5 seconds (configurable) and:
1. Checks filesystem for expected files per phase
2. Reads git log for recent commits
3. Infers agent activity from commit messages
4. Calculates progress percentages
5. Renders colored output in terminal

### Requirements
- Python 3.11+
- Standard library only (no external deps)

### Customization

To add more expected files to a phase, edit `PHASE_FILES` dictionary in the script.

To adjust timeline, edit `TIMELINE` list (format: `(minutes_from_start, description)`).

---

## Example Output

```
================================================================================
CODE INGESTION SYSTEM - BUILD PROGRESS DASHBOARD
================================================================================

⏱️  Elapsed: 23m 47s
📁 Total files: 156 Python files
📊 Overall progress: 34.2%
⏳ ~6 hours remaining

Phase Progress:
  ████████████████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  Phase 1 - Foundation: 100.0%
  ██████████████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  Phase 2.1-2.2 - CPG & Cross-File: 87.5%
  ████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  Phase 2.3-2.7 - Summarization & Embeddings: 40.0%
  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  Phase 3 - Storage Integration: 0.0%
  ...

Agent Status:
  foundation-free            ● Working - Last commit: "feat: add Prometheus metrics m...
  cpg-free                   ⏳ Waiting/Planning
  summarization-free         ⏳ Waiting/Planning
  storage-free               ⏳ Waiting/Planning
  ...

Recent Commits:
  a1b2c3d foundation-free: feat: implement CPGBuilder stub with Tree-sitter
  d4e5f6g cpg-free:     feat: add cross-file import edge detection
  ...

Upcoming Milestones:
  +5m      Foundation Phase 1 complete (poetry, CI, logging)
  +20m     CPG builder ready (Tree-sitter integration)
  ...
```

---

## Troubleshooting

**No files showing as complete?**
- Agents may still be writing tests. Wait a few minutes.
- Check that agents are running: `ps aux | grep claude`

**Dashboard not updating?**
- Press Ctrl+C and restart
- Check file permissions on `scripts/progress_dashboard.py`

**Estimated time seems off?**
- Early estimates are noisy. Wait until at least 1 phase is complete for better estimate.

---

## Advanced: Integrate into CI

Add to `.github/workflows/progress.yml` to post updates to a GitHub comment or external dashboard.
