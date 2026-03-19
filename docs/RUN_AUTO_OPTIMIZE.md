# Running Self-Improving Agent Experiments

This guide covers both optimization systems:
- **Level 2 — `skills auto-optimize`**: searches over skill text (behavioral instructions)
- **Level 3 — `agents auto-optimize`**: searches over agent configuration (system prompt, tools, step budget)

Run them independently, or in sequence to explore how each level of change affects task performance.

---

## Prerequisites

```bash
# Install dependencies
uv sync

# Verify the CLI is available — you should see benchmark, skills, and agents subcommands
uv run skilllab --help

# Confirm API key is set (see .env.example for all variables)
echo $ANTHROPIC_API_KEY   # or $OPENAI_API_KEY depending on LLM_PROVIDER in .env
```

---

## Step 1 — Establish a Baseline Benchmark

Before running any optimization, record current performance across all three regimes. This is your ground truth for measuring improvement.

```bash
uv run skilllab benchmark run \
  --regimes no-skill,full-library,retrieved-skill \
  --output-dir artifacts/runs/baseline-$(date +%Y%m%d)
```

This runs all 9 tasks under each regime and writes:
- `artifacts/runs/baseline-YYYYMMDD/results.json` — raw per-task results
- `artifacts/runs/baseline-YYYYMMDD/summary.md` — regime comparison table
- `artifacts/runs/baseline-YYYYMMDD/traces/` — full agent traces per task

**What to look for:**

| Column | What it tells you |
|--------|-------------------|
| `success_rate` | Fraction of tasks where the agent fully passed |
| `avg_judge_score` | Overall quality (0–1); weighted accuracy/completeness/tool_use |
| `avg_input_tokens` | Context pressure; full-library will be highest |
| `process_goal_pass_rate` | Did the agent call the right tools? |
| `skill_precision` | Did retrieved-skill avoid selecting irrelevant skills? |

Save the output path — you will compare against it after optimization.

---

## Step 2 — Choose Your Optimization Level

**Use Level 2 (skills) when:**
- The agent already uses the right tools but produces incomplete or inaccurate answers
- The judge rationale mentions missing behaviors that could be encoded as rules (e.g. "did not verify units", "skipped normalization step")
- You want cheap, fast, interpretable improvements — skill text is easy to read and diff

**Use Level 3 (agents) when:**
- The agent calls wrong tools, loops excessively, or ignores parts of its task
- The system prompt is too generic for the task at hand
- You want to search for a fundamentally different agent posture — not just better instructions, but a different tool set or reasoning approach
- Level 2 has already plateaued and further gains require structural changes

**Use both in sequence when:**
- You want to know the contribution of each level independently
- You want to build a full evidence story: default → optimized skills → optimized agent config

---

## Part A — Level 2: Skill Optimization

### A1 — Find Underperforming Skills

```bash
# Identify which skills have the most impact when removed
uv run skilllab benchmark run \
  --regimes full-library \
  --ablate-skills \
  --output-dir artifacts/runs/ablation-$(date +%Y%m%d)

# The ablation table ranks skills by performance drop when removed
# Start with the highest-impact skills (most negative delta)
```

Or read the judge rationale for a specific task to see what behavior is missing:

```bash
cat artifacts/runs/baseline-YYYYMMDD/traces/{task_id}__retrieved-skill.json | \
  python -c "import json,sys; d=json.load(sys.stdin); print(d.get('judge',{}).get('rationale',''))"
```

### A2 — Dry-Run First

Always run one dry-run iteration before committing to a full run:

```bash
uv run skilllab skills auto-optimize \
  --skill-path .claude/skills/math-solver/SKILL.md \
  --task-ids math_solver_combinatorics \
  --max-iters 1 \
  --population-size 3 \
  --dry-run
```

What happens: baseline runs → current skill runs → 3 revisions generated in parallel → each evaluated → nothing written to disk.

Read the output:
```bash
# Start here
cat "artifacts/runs/auto-optimize-math-solver-*/optimization_report.md"

# Compare a candidate with the current skill
diff .claude/skills/math-solver/SKILL.md \
     "artifacts/runs/auto-optimize-math-solver-*/candidates/iter01_candidate00.md"
```

### A3 — Full Autonomous Skill Optimization

**Human-in-the-loop (default — recommended for first runs):**

```bash
uv run skilllab skills auto-optimize \
  --skill-path .claude/skills/math-solver/SKILL.md \
  --task-ids math_solver_combinatorics \
  --max-iters 5 \
  --score-threshold 0.85 \
  --population-size 3
```

Terminal output:
```
Auto-optimizing math-solver
  Tasks:       math_solver_combinatorics
  Max iters:   5  |  Threshold: 0.85  |  Population: 3
  Auto-apply:  no — candidates saved only

  Iter 01: best score 0.712  candidates=3  promoted=1
  Iter 02: best score 0.751  candidates=3  promoted=1
  Iter 03: best score 0.751  candidates=3  promoted=0
  Iter 04: best score 0.751  candidates=3  promoted=0
  Converged: True  (no_improvement)

┌───────────┬───────┬────────┬──────────┐
│ Iteration │ Score │ Delta  │ Promoted │
│ 0         │ 0.660 │ —      │ —        │
│ 1         │ 0.712 │ +0.052 │ 1        │
│ 2         │ 0.751 │ +0.039 │ 1        │
│ 3         │ 0.751 │ +0.000 │ —        │
│ 4         │ 0.751 │ +0.000 │ —        │
└───────────┴───────┴────────┴──────────┘
```

Apply the best candidate:
```bash
uv run skilllab skills apply \
  --candidate-path "artifacts/runs/auto-optimize-math-solver-*/candidates/iter02_candidate01.md" \
  --skill-path .claude/skills/math-solver/SKILL.md
```

**Fully autonomous (auto-apply on each promotion):**

```bash
uv run skilllab skills auto-optimize \
  --skill-path .claude/skills/math-solver/SKILL.md \
  --task-ids math_solver_combinatorics \
  --max-iters 5 --score-threshold 0.85 --population-size 3 \
  --auto-apply
```

Each promoted candidate is written directly to the skill file; previous versions are archived to `_history/`.

**Multi-task optimization (stronger signal):**

```bash
uv run skilllab skills auto-optimize \
  --skill-path .claude/skills/pricing-auditor/SKILL.md \
  --task-ids pricing_audit_normalization,benchmark_strategy_comparison \
  --max-iters 5 --population-size 3
```

### A4 — Track and Inspect

```bash
# Watch trajectory update in real time
watch -n 5 cat "artifacts/runs/auto-optimize-*/score_trajectory.json"

# Inspect candidates as they are generated
ls -la "artifacts/runs/auto-optimize-*/candidates/"

# Read the full report
cat "artifacts/runs/auto-optimize-*/optimization_report.md"
```

### A5 — Confirm the Improvement

```bash
uv run skilllab benchmark run \
  --regimes no-skill,retrieved-skill \
  --task-ids math_solver_combinatorics \
  --output-dir artifacts/runs/post-skill-optimize-$(date +%Y%m%d)

# Compare
cat artifacts/runs/baseline-YYYYMMDD/summary.md
cat artifacts/runs/post-skill-optimize-YYYYMMDD/summary.md
```

Rollback if needed:
```bash
ls .claude/skills/math-solver/_history/
cp .claude/skills/math-solver/_history/SKILL-iter01-TIMESTAMP.md \
   .claude/skills/math-solver/SKILL.md
```

---

## Part B — Level 3: Agent Configuration Search

Level 3 does not modify skill files. It searches for a better `AgentConfig` — the combination of system prompt, available tools, and step budget that produces the best performance on your tasks.

### B1 — Understand What Gets Searched

An `AgentConfig` has three dimensions:

| Dimension | Default | What the meta-agent can change |
|-----------|---------|-------------------------------|
| `system_prompt` | Generic research-agent instruction | Task-specific reasoning instructions, output format guidance, domain focus |
| `tool_names` | All 4 tools | Remove tools that cause confusion; retain only what the task needs |
| `max_steps` | 8 | Increase if the agent runs out of steps; decrease if it loops wastefully |

The meta-agent reads the failure trace and proposes JSON:
```json
{
  "name": "math-focused-v2",
  "system_prompt": "You are a research agent specializing in quantitative tasks...",
  "tool_names": ["calculator", "search_documents"],
  "max_steps": 10
}
```

### B2 — Dry-Run First

```bash
uv run skilllab agents auto-optimize \
  --task-ids math_solver_combinatorics \
  --max-iters 1 \
  --population-size 3 \
  --dry-run
```

What happens: baseline runs → initial config runs → 3 candidate configs proposed in parallel → each evaluated → nothing written.

Read the output:
```bash
# See what configurations were proposed
cat "artifacts/runs/agent-optimize-default-*/candidates/iter01_candidate00.json"
cat "artifacts/runs/agent-optimize-default-*/candidates/iter01_candidate01.json"

# Read the trajectory and result
cat "artifacts/runs/agent-optimize-default-*/score_trajectory.json"
cat "artifacts/runs/agent-optimize-default-*/agent_optimization_result.json"
```

Inspect what changed between candidates:
```bash
python -c "
import json
for i in range(3):
    c = json.load(open(f'artifacts/runs/agent-optimize-default-TIMESTAMP/candidates/iter01_candidate0{i}.json'))
    print(f'--- Candidate {i}: {c[\"name\"]} ---')
    print(f'  Tools: {c[\"tool_names\"]}')
    print(f'  Max steps: {c[\"max_steps\"]}')
    print(f'  Prompt (first 100): {c[\"system_prompt\"][:100]}')
    print()
"
```

### B3 — Full Autonomous Agent Search

**Human-in-the-loop (default):**

```bash
uv run skilllab agents auto-optimize \
  --task-ids math_solver_combinatorics \
  --max-iters 5 \
  --score-threshold 0.85 \
  --population-size 3
```

Terminal output:
```
Agent Architecture Search  (Level 3)
  Tasks:       math_solver_combinatorics
  Max iters:   5  |  Threshold: 0.85  |  Population: 3
  Auto-apply:  no — configs saved only

  Iter 01: best score 0.741  candidates=3  promoted=1
  Iter 02: best score 0.798  candidates=3  promoted=1
  Iter 03: best score 0.798  candidates=3  promoted=0
  Iter 04: best score 0.798  candidates=3  promoted=0
  Converged: True  (no_improvement)

Final Config: math-focused-v2
  Tools:     ['calculator', 'search_documents', 'read_document']
  Max steps: 10
  Prompt:    You are a benchmarked research agent specializing in...

Artifacts written to artifacts/runs/agent-optimize-default-TIMESTAMP
Final config:  artifacts/runs/agent-optimize-default-TIMESTAMP/final_config.json
```

**Fully autonomous:**

```bash
uv run skilllab agents auto-optimize \
  --task-ids math_solver_combinatorics \
  --max-iters 5 --score-threshold 0.85 --population-size 3 \
  --auto-apply
```

Each promoted config is written to `current_config.json` in the output directory. The final result is always at `final_config.json`.

**Multi-task search (recommended):**

```bash
uv run skilllab agents auto-optimize \
  --task-ids math_solver_combinatorics,pricing_audit_normalization \
  --max-iters 5 --population-size 3
```

**Resume from a previous run's best config:**

```bash
uv run skilllab agents auto-optimize \
  --task-ids math_solver_combinatorics \
  --initial-config artifacts/runs/agent-optimize-default-TIMESTAMP/final_config.json \
  --max-iters 5 --population-size 3
```

This continues searching from where the last run left off, using the best config found as the new starting point.

### B4 — Track and Inspect

```bash
# Watch trajectory update in real time
watch -n 5 cat "artifacts/runs/agent-optimize-*/score_trajectory.json"

# List candidate configs as they are generated
ls "artifacts/runs/agent-optimize-*/candidates/"

# Read a specific candidate
cat "artifacts/runs/agent-optimize-*/candidates/iter02_candidate01.json"

# Compare two candidate configs
python -c "
import json
a = json.load(open('artifacts/runs/agent-optimize-TIMESTAMP/candidates/iter01_candidate00.json'))
b = json.load(open('artifacts/runs/agent-optimize-TIMESTAMP/candidates/iter01_candidate01.json'))
print('Tools A:', a['tool_names'])
print('Tools B:', b['tool_names'])
print('Steps A:', a['max_steps'], '  Steps B:', b['max_steps'])
"
```

### B5 — Confirm the Improvement

```bash
# Run the benchmark with the best agent config found
# The config is already saved to final_config.json — the next iteration picks it up automatically
# To validate it in the benchmark harness, use agents auto-optimize with max-iters 1 and dry-run
uv run skilllab agents auto-optimize \
  --task-ids math_solver_combinatorics \
  --initial-config artifacts/runs/agent-optimize-default-TIMESTAMP/final_config.json \
  --max-iters 1 \
  --dry-run

# Check the score_trajectory.json — position [0] is the initial score for the loaded config
cat "artifacts/runs/agent-optimize-*/score_trajectory.json"
```

---

## Part C — Running Both Levels Together

To measure the combined effect of skill optimization and agent configuration search, run them in sequence and compare all four states.

### C1 — The Full Evidence Run

```bash
# State 0: no skills, default agent config (pure base model)
uv run skilllab benchmark run --regimes no-skill \
  --output-dir artifacts/runs/evidence/00-no-skill

# State 1: original hand-authored skills, default config
uv run skilllab benchmark run --regimes retrieved-skill \
  --output-dir artifacts/runs/evidence/01-original-skills

# State 2: autonomously optimized skills, default config
# (run skills auto-optimize first, then:)
uv run skilllab benchmark run --regimes retrieved-skill \
  --output-dir artifacts/runs/evidence/02-optimized-skills

# State 3: default skills, autonomously optimized agent config
# (run agents auto-optimize, save final_config.json, then evaluate manually)
# Note: benchmark run does not yet accept --agent-config; use agents auto-optimize
# with --max-iters 1 --dry-run to score a specific config
```

### C2 — Compare All States

```bash
for state in 00-no-skill 01-original-skills 02-optimized-skills; do
  echo "=== $state ==="
  uv run skilllab benchmark summarize \
    --results artifacts/runs/evidence/$state/results.json
done
```

### C3 — What the Numbers Mean

| Comparison | What it shows |
|------------|---------------|
| State 0 → State 1 | Value of hand-authored skills (Level 1 baseline) |
| State 1 → State 2 | Additional value from autonomous skill optimization (Level 2) |
| State 0 → State 2 | Full gain from skill system end-to-end |
| Level 3 run: initial → final score | Value of agent configuration search (Level 3) |
| Level 2 vs Level 3 gain | Which dimension matters more for your task |

A compelling result looks like:
- `avg_judge_score`: 0.55 (no-skill) → 0.68 (original skills) → 0.79 (optimized skills)
- Agent config search adds another +0.05 to +0.12 by tuning system prompt and tools
- Total lift from the system: no-skill 0.55 → fully optimized agent 0.85+

---

## Observing What Changed

### Read the optimization reports

```bash
# Level 2: full skill optimization report
cat "artifacts/runs/auto-optimize-*/optimization_report.md"

# Level 3: score trajectory and candidate summary
cat "artifacts/runs/agent-optimize-*/score_trajectory.json"
cat "artifacts/runs/agent-optimize-*/agent_optimization_result.json" | \
  python -c "import json,sys; d=json.load(sys.stdin); print('Final config:', d['final_config']['name'], '| Score:', d['final_score'])"
```

### See exactly what changed in the skill

```bash
# Current optimized skill vs original
git diff .claude/skills/math-solver/SKILL.md

# Compare two history versions
diff .claude/skills/math-solver/_history/SKILL-iter00-*.md \
     .claude/skills/math-solver/_history/SKILL-iter02-*.md
```

### See exactly what changed in the agent config

```bash
# Compare initial config (default) with final config
python -c "
import json
default = {'system_prompt': open('src/agent_skills_lab/agent.py').read().split('\"\"\"')[1][:200], 'tool_names': ['search_documents','read_document','list_documents','calculator'], 'max_steps': 8}
final = json.load(open('artifacts/runs/agent-optimize-TIMESTAMP/final_config.json'))
print('=== Tool changes ===')
print('Before:', ['search_documents','read_document','list_documents','calculator'])
print('After: ', final['tool_names'])
print()
print('=== Step budget ===')
print('Before: 8  After:', final['max_steps'])
print()
print('=== System prompt diff ===')
print('Final prompt (first 300 chars):')
print(final['system_prompt'][:300])
"
```

### Read a full agent trace

```bash
cat artifacts/runs/auto-optimize-*/traces/math_solver_combinatorics__current-skill-iter02.json | \
  python -c "
import json, sys
d = json.load(sys.stdin)
print('Score:', d.get('judge_score'))
print('Passed:', d.get('passed'))
print('Tool calls:', [e['name'] for e in d.get('tool_events', [])])
print('Rationale:', d.get('judge', {}).get('rationale', ''))
"
```

---

## Troubleshooting

### Score is not improving (either level)

1. **Initial score already high (> 0.8):** Little room to improve on this task. Try a harder task or a task where the agent is clearly struggling.
2. **Initial score very low (< 0.3):** The task may be too far outside the agent's capability. Check the trace — if the agent is not calling any tools, the issue is likely the system prompt's clarity, not its content. Level 3 is the right tool here.
3. **Add more tasks:** `--task-ids task1,task2` gives the meta-agent more diverse failure signals.
4. **Increase population:** `--population-size 5` generates more varied candidates.

### Level 3 candidates look identical to each other

The meta-agent's temperature controls diversity. At `temperature=0` (the default), the proposals will be nearly identical. This is expected. The practical mitigation is increasing `--population-size` — even with similar proposals, one will usually score slightly differently on evaluation.

### Level 3 candidate has fewer tools than expected

The meta-agent intentionally proposes smaller tool sets when traces show tools being called unnecessarily. This is a feature — the agent often performs better with fewer tools because it cannot make wrong calls. Review the candidate JSON to confirm the remaining tools make sense for the task.

### Convergence reason is `max_iters`

The loop ran all iterations without hitting the score threshold or the no-improvement plateau. Options:
- `--max-iters 10` allows more exploration
- `--score-threshold 0.75` is a more achievable target for difficult tasks
- Accept the best score found: load `final_config.json` or apply the best `.md` candidate manually

### Level 3 run produced `final_config.json` with name `default-fallback`

The meta-agent's JSON response failed to parse on every call (network issue, model refusal, or consistently invalid JSON). The fallback returns a copy of the current config under a `-fallback` suffix. Check the warnings in `agent_optimization_result.json`.

### Want to resume a Level 3 run that stopped early

```bash
uv run skilllab agents auto-optimize \
  --task-ids math_solver_combinatorics \
  --initial-config artifacts/runs/agent-optimize-default-TIMESTAMP/final_config.json \
  --max-iters 5 --population-size 3
```

The `initial-config` flag loads any previously saved config as the starting point.

---

## Quick Reference

```bash
# ── Level 2: Skill Optimization ──────────────────────────────────────

# Dry-run (one iteration, no writes)
uv run skilllab skills auto-optimize \
  --skill-path .claude/skills/{skill}/SKILL.md \
  --task-ids {task_id} --dry-run

# Full autonomous run
uv run skilllab skills auto-optimize \
  --skill-path .claude/skills/{skill}/SKILL.md \
  --task-ids {task_id} \
  --max-iters 5 --score-threshold 0.85 --population-size 3

# Apply best candidate
uv run skilllab skills apply \
  --candidate-path artifacts/runs/auto-optimize-*/candidates/iter{N}_candidate{M}.md \
  --skill-path .claude/skills/{skill}/SKILL.md

# Roll back a skill
cp .claude/skills/{skill}/_history/SKILL-{label}-{timestamp}.md \
   .claude/skills/{skill}/SKILL.md

# Lint all skills
uv run skilllab skills lint .claude/skills/


# ── Level 3: Agent Configuration Search ──────────────────────────────

# Dry-run (one iteration, no writes)
uv run skilllab agents auto-optimize \
  --task-ids {task_id} --dry-run

# Full run
uv run skilllab agents auto-optimize \
  --task-ids {task_id} \
  --max-iters 5 --score-threshold 0.85 --population-size 3

# Resume from a saved config
uv run skilllab agents auto-optimize \
  --task-ids {task_id} \
  --initial-config artifacts/runs/agent-optimize-*/final_config.json \
  --max-iters 5


# ── Benchmarking ──────────────────────────────────────────────────────

# Full baseline benchmark
uv run skilllab benchmark run \
  --regimes no-skill,full-library,retrieved-skill

# Targeted benchmark for specific tasks
uv run skilllab benchmark run \
  --regimes no-skill,retrieved-skill \
  --task-ids {task_id}

# Ablation: which skills matter most
uv run skilllab benchmark run --regimes full-library --ablate-skills

# Compare two result files
uv run skilllab benchmark summarize --results artifacts/runs/{run}/results.json
```
