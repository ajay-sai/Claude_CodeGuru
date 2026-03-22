#!/usr/bin/env python3
"""
Realtime Progress Dashboard for Code Ingestion System Build
Monitors agent progress, git commits, file creation, and displays milestones.

Usage: python scripts/progress_dashboard.py [--refresh 30]
"""

import os
import sys
import time
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

# ANSI colors (work on Windows with colorama or newer terminals)
class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    PURPLE = '\033[95m'
    END = '\033[0m'
    BOLD = '\033[1m'

# Simple text symbols (no emojis for Windows compatibility)
SYMBOLS = {
    "working": "▶",
    "complete": "✓",
    "waiting": "⏳",
    "elapsed": "⏱",
}

# Expected files per phase
PHASE_FILES = {
    "Phase 1 - Foundation": [
        "pyproject.toml",
        "Makefile",
        ".github/workflows/ci.yml",
        "src/config/settings.py",
        "src/config/logging_config.py",
        "src/metrics/metrics.py",
        "tests/unit/test_settings.py",
        "tests/unit/test_logging.py",
        "tests/unit/test_metrics.py",
    ],
    "Phase 2.1 - CPG Builder": [
        "src/cpg/models.py",
        "src/cpg/builder.py",
        "tests/unit/test_cpg_builder.py",
    ],
    "Phase 2.2 - Cross-File Edges": [
        "src/cpg/cross_file.py",
        "tests/unit/test_cross_file_edges.py",
    ],
    "Phase 2.3-2.7 - Summarization & Embeddings": [
        "src/summarization/agent.py",
        "src/summarization/prompts.py",
        "src/embeddings/generator.py",
        "tests/unit/test_summarizer.py",
        "tests/unit/test_embeddings.py",
    ],
    "Phase 3 - Storage Integration": [
        "src/metadata/models.py",
        "src/metadata/store.py",
        "src/graph/graph_client.py",
        "src/vector/vector_client.py",
        "src/ingestion/orchestrator.py",
        "tests/integration/test_ingestion_orchestrator.py",
    ],
    "Phase 4 - Query & Orchestration": [
        "src/api/routes/query.py",
        "src/api/models.py",
        "src/orchestration/ipm.py",
        "src/orchestration/router.py",
        "tests/unit/test_ipm.py",
        "tests/unit/test_router.py",
        "tests/integration/test_query_api.py",
    ],
    "Phase 5 - Tool Adapters": [
        "src/adapters/base.py",
        "src/adapters/claude_code.py",
        "src/adapters/gemini.py",
        "tests/unit/test_claude_adapter.py",
    ],
    "Phase 6 - Testing & Evaluation": [
        "tests/fixtures/repos/",
        "tests/golden/",
        "tests/benchmarks/",
        "evaluation/swebench_eval.py",
        "evaluation/metrics.py",
    ],
    "Phase 7-8 - Deployment & Production": [
        "k8s/",
        ".github/workflows/build-docker.yml",
        "monitoring/prometheus/prometheus.yml",
        "src/agents/cartographer.py",
        "src/agents/scout.py",
    ],
}

# Agent assignments
AGENT_PHASES = {
    "foundation-free": "Phase 1 - Foundation",
    "cpg-free": "Phase 2.1-2.2 - CPG & Cross-File",
    "summarization-free": "Phase 2.3-2.7 - Summarization & Embeddings",
    "storage-free": "Phase 3 - Storage Integration",
    "query-free": "Phase 4 - Query & Orchestration",
    "adapters-free": "Phase 5 - Tool Adapters",
    "testing-free": "Phase 6 - Testing & Evaluation",
    "deployment-free": "Phase 7-8 - Deployment & Production",
}

# Expected timeline (in minutes from start)
TIMELINE = [
    (0, "Build started - agents initializing"),
    (5, "Foundation Phase 1 complete (poetry, CI, logging)"),
    (20, "CPG builder ready (Tree-sitter integration)"),
    (45, "Summarization & embeddings working"),
    (70, "Storage integration complete (all DBs)"),
    (90, "Query API operational (/query endpoint)"),
    (105, "Tool adapters ready (Claude Code integration)"),
    (120, "Test suite ≥90% coverage, benchmarks baseline"),
    (150, "SWE-Bench+ evaluation complete"),
    (180, "Kubernetes deployment ready"),
    (210, "Multi-agent (Cartographer/Scout) implemented"),
    (240, "Performance tuning complete"),
    (270, "Production-ready system delivered"),
]

def run_cmd(cmd: str) -> str:
    """Run shell command and return output"""
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, cwd=ROOT_DIR
        )
        return result.stdout.strip()
    except:
        return ""

def get_git_log(count: int = 10) -> List[Tuple[str, str, str]]:
    """Get recent commits: (hash, author, message)"""
    output = run_cmd(f"git log --oneline -{count} --all")
    commits = []
    for line in output.split('\n')[:count]:
        if line:
            parts = line.split(' ', 1)
            if len(parts) == 2:
                hash_short, message = parts
                commits.append((hash_short, "agent", message))
    return commits

def check_file_exists(filepath: str) -> bool:
    """Check if file/dir exists in project"""
    return os.path.exists(os.path.join(ROOT_DIR, filepath))

def count_files_in_dir(dirpath: str) -> int:
    """Count Python files in directory"""
    full_dir = os.path.join(ROOT_DIR, dirpath)
    if not os.path.exists(full_dir):
        return 0
    py_files = list(Path(full_dir).rglob("*.py"))
    return len(py_files)

def get_agent_activity() -> Dict[str, str]:
    """Infer agent activity from recent commits"""
    commits = get_git_log(20)
    agent_activity = {}
    for hash_short, author, message in commits:
        # Extract agent name from commit message if tagged
        for agent in AGENT_PHASES.keys():
            if agent in message.lower() or any(phase in message for phase in AGENT_PHASES.values()):
                agent_activity[agent] = f"Last commit: {message[:50]}..."
                break
    return agent_activity

def calculate_phase_progress() -> Dict[str, float]:
    """Calculate completion percentage for each phase based on expected files"""
    progress = {}
    for phase, files in PHASE_FILES.items():
        if not files:
            progress[phase] = 0.0
            continue
        existing = sum(1 for f in files if check_file_exists(f))
        progress[phase] = (existing / len(files)) * 100
    return progress

def get_total_project_files() -> int:
    """Count total Python files in src/ and tests/"""
    src_files = count_files_in_dir("src")
    test_files = count_files_in_dir("tests")
    return src_files + test_files

def get_estimated_time_remaining() -> str:
    """Estimate time remaining based on progress"""
    total_phases = len(PHASE_FILES)
    completed_phases = sum(1 for p in calculate_phase_progress().values() if p >= 95)
    progress_pct = completed_phases / total_phases * 100

    # Find next milestone
    now = time.time()
    elapsed_minutes = (now - START_TIME) / 60
    if elapsed_minutes < 1:
        return "[Calculating...]"

    rate = progress_pct / elapsed_minutes  # % per minute
    if rate < 0.1:
        return "[Stalled or early stage]"

    remaining_pct = 100 - progress_pct
    est_minutes = remaining_pct / rate if rate > 0 else 0
    hours = int(est_minutes // 60)
    mins = int(est_minutes % 60)
    if hours > 0:
        return f"[~{hours}h {mins}m remaining]"
    else:
        return f"[~{mins}m remaining]"

def render_dashboard():
    """Render the full dashboard"""
    os.system('cls' if os.name == 'nt' else 'clear')

    print(f"{Colors.HEADER}{'='*80}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.BLUE}CODE INGESTION SYSTEM - BUILD PROGRESS DASHBOARD{Colors.END}")
    print(f"{Colors.HEADER}{'='*80}{Colors.END}\n")

    # Header with time
    elapsed = time.time() - START_TIME
    print(f"{SYMBOLS['elapsed']} Elapsed: {int(elapsed//60)}m {int(elapsed%60)}s")
    print(f"📁 Total files: {get_total_project_files()} Python files")
    print(f"📊 Overall progress: {sum(calculate_phase_progress().values())/len(PHASE_FILES):.1f}%")
    print(f"⏳ {get_estimated_time_remaining()}\n")

    # Phase progress
    print(f"{Colors.BOLD}Phase Progress:{Colors.END}")
    progress = calculate_phase_progress()
    for phase, pct in progress.items():
        bar_len = 30
        filled = int(bar_len * pct / 100)
        bar = '█' * filled + '░' * (bar_len - filled)

        # Color based on completion
        if pct >= 100:
            color = Colors.GREEN
        elif pct >= 50:
            color = Colors.YELLOW
        elif pct > 0:
            color = Colors.CYAN
        else:
            color = Colors.RED

        # Truncate phase name for display
        phase_display = phase.split(' - ')[0] if ' - ' in phase else phase
        print(f"  {color}{bar}{Colors.END} {phase_display}: {pct:5.1f}%")

    print()

    # Agent status
    print(f"{Colors.BOLD}Agent Status:{Colors.END}")
    agent_activity = get_agent_activity()
    for agent, phase in AGENT_PHASES.items():
        if agent in agent_activity:
            status = f"{Colors.GREEN}{SYMBOLS['working']} Working{Colors.END} - {agent_activity[agent]}"
        else:
            # Check if phase files exist
            phase_name = phase.split(' - ')[0]
            phase_complete = any(phase_name in p and calculate_phase_progress()[p] >= 95 for p in PHASE_FILES.keys())
            if phase_complete:
                status = f"{Colors.GREEN}{SYMBOLS['complete']} Complete{Colors.END}"
            else:
                status = f"{Colors.YELLOW}{SYMBOLS['waiting']} Waiting/Planning{Colors.END}"

        print(f"  {Colors.PURPLE}{agent:25s}{Colors.END} {status}")
        print(f"     {Colors.BLUE}Phase: {phase}{Colors.END}")

    print()

    # Recent commits
    print(f"{Colors.BOLD}Recent Commits:{Colors.END}")
    commits = get_git_log(5)
    if commits:
        for hash_short, _, message in commits:
            print(f"  {Colors.CYAN}{hash_short}{Colors.END} {message[:70]}")
    else:
        print(f"  {Colors.YELLOW}No commits yet - agents may be writing tests{Colors.END}")

    print()

    # Next milestones
    print(f"{Colors.BOLD}Upcoming Milestones:{Colors.END}")
    current_minutes = elapsed / 60
    for time_min, milestone in TIMELINE:
        if time_min > current_minutes:
            if time_min < 60:
                time_str = f"[+{int(time_min)}m]"
            else:
                time_str = f"[+{int(time_min//60)}h {int(time_min%60)}m]"
            print(f"  {Colors.CYAN}{time_str:12s}{Colors.END} {milestone}")
            if time_min > current_minutes + 30:
                break

    print()
    print(f"{Colors.HEADER}{'='*80}{Colors.END}")
    print(f"Press Ctrl+C to exit. Refreshing every 5 seconds...")

def main():
    global ROOT_DIR, START_TIME
    ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    START_TIME = time.time()

    refresh_interval = 5
    if len(sys.argv) > 2 and sys.argv[1] == '--refresh':
        try:
            refresh_interval = int(sys.argv[2])
        except:
            pass

    try:
        while True:
            render_dashboard()
            time.sleep(refresh_interval)
    except KeyboardInterrupt:
        print("\n\nDashboard stopped.")
        sys.exit(0)

if __name__ == "__main__":
    main()
