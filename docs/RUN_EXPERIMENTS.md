# Run Experiments

This document explains **what this project does, how it works under the hood in plain English, and how to run experiments step by step**.

---

## What Is This Project? (Plain English)

Imagine you are training a new employee. You have two choices:

- **Option A**: Give them the entire company handbook and let them figure it out.
- **Option B**: Before each task, hand them only the one-page cheat sheet relevant to that specific task.

This project measures which approach works better for AI agents — and by how much.

In AI terms:
- The "employee" is an **LLM agent** (Claude or GPT) that uses tools to complete tasks.
- The "cheat sheets" are called **skills** — short instruction files stored in `.claude/skills/`.
- The project runs the same tasks three ways and measures which way produces better results for less cost.

---

## How It Works Under the Hood (Plain English)

### Step 1 — The Agent Gets a Task

A task is a question or instruction stored in `data/tasks/default_tasks.json`. For example:

> "Review this Python function and return JSON with the code smells you find."

There are 9 tasks total, covering: benchmark analysis, pricing audits, code review, data analysis, debugging, math, reasoning, and skill drafting.

### Step 2 — The Agent Gets Tools

The agent does not just think — it can call tools to look things up:

| Tool | What It Does |
|------|-------------|
| `search_documents` | Keyword search across local files in `data/documents/` |
| `read_document` | Read the full content of a specific local file |
| `list_documents` | See what documents are available |
| `calculator` | Do arithmetic safely (avoids LLM math mistakes) |

Think of these as the agent's hands — it can search, read, and calculate, but only using what's in the local folder.

### Step 3 — The Skill Regime Changes What the Agent Knows

Before the agent starts, it receives a **system prompt** — instructions that set its mindset. The experiment tests three versions:

```
no-skill          →  Base instructions only. Agent figures it out alone.
full-library      →  Base + ALL 10 skills injected. Agent gets every cheat sheet.
retrieved-skill   →  Base + only the 2 most relevant skills. Smart selection.
```

For `retrieved-skill`, the system uses **TF-IDF** (a classic search algorithm) to pick the most relevant skills. It works like a search engine: it looks at which words in the task question match which words in each skill file, weighted by how rare those words are. Rare, specific words count more than common words.

### Step 4 — The Agent Thinks and Acts (LangGraph)

The agent runs in a loop:
1. Read the task and system prompt.
2. Decide: should I call a tool, or do I have enough to answer?
3. If tool → call the tool → read the result → go back to step 2.
4. If done → write the final answer.

This loop is built with **LangGraph**, which is like a flowchart engine that makes each step explicit and traceable. Every tool call, every model response, and every token count is recorded.

```
Task + Skills
     ↓
  LLM thinks
     ↓
 Call a tool?  ──YES──→  Run tool → Back to LLM
     ↓ NO
 Final answer
```

### Step 5 — A Judge Evaluates the Answer

After the agent answers, a **second LLM call** (the judge) scores the response on three dimensions:

| Dimension | What It Checks | Weight |
|-----------|---------------|--------|
| Accuracy | Is the answer factually correct? | 60% |
| Completeness | Did it cover everything asked? | 25% |
| Tool use | Did it use tools appropriately? | 15% |

On top of that, **deterministic checks** verify mechanical requirements: Is the JSON valid? Are all required keys present? Is the word count under the limit?

Both scores combine into one `passed` verdict (true/false) and a `judge_score` (0–1).

### Step 6 — Metrics Are Computed

Every run records:

| Metric | What It Measures |
|--------|-----------------|
| `success_rate` | Fraction of tasks the agent passed |
| `avg_judge_score` | Average quality score (0–1) |
| `avg_input_tokens` | How much context was consumed |
| `avg_total_cost_usd` | Real dollar cost of the API calls |
| `median_latency_seconds` | How long it took |
| `avg_tool_calls` | How much work the agent did |
| `context_savings` | Tokens saved by retrieval vs. full library |

### Step 7 — Traces Are Saved

Every single run writes a detailed trace to `artifacts/runs/latest/traces/`. A trace is a JSON file that records the full conversation: what the agent was told, what tools it called, what it answered, and what the judge said. This is how you debug failures and optimize skills.

### Step 8 — Skills Can Be Improved from Traces (Human-in-the-Loop)

If a skill performed poorly, you can run the optimizer:

1. It re-runs the task without the skill (baseline).
2. It re-runs the task with the skill (comparison).
3. It feeds both traces to an optimizer LLM and asks: "What one change to the skill would fix the failure?"
4. It saves the proposed revision and asks you: "Apply it? Yes/No."
5. It archives the old version to `.claude/skills/<name>/_history/` before overwriting.

You can repeat this across **multiple iterations**, so each round improves on the last — like iterative prompt engineering, but driven by real task traces.

---

## The Skill Library (`.claude/skills/`)

Skills are short markdown files with YAML headers. They tell the agent *when* to behave a certain way and *what rules to follow*. Think of them as role-specific instruction cards.

| Skill | When It Activates | Key Behavior It Enforces |
|-------|-------------------|--------------------------|
| `benchmark-strategist` | Benchmark comparison tasks | Read results first, use calculator for deltas |
| `pricing-auditor` | Token cost / pricing tasks | Normalize to $/1M tokens, use calculator |
| `code-reviewer` | Code quality tasks | Name anti-patterns, provide refactored snippet |
| `data-analyst` | Statistics / dataset tasks | Show formula, use calculator for all math |
| `math-solver` | Combinatorics / algebra | Step-by-step with calculator, state formula first |
| `debugging-guide` | Stack trace / exception tasks | Read full trace, name exact exception, minimal fix |
| `general-reasoner` | Tradeoff / comparison tasks | Clear winner, concrete failure modes, no hedging |
| `skill-author` | Skill drafting tasks | YAML frontmatter, concise bullets, under 220 words |
| `structured-benchmark-reporter` | JSON output tasks | Match schema exactly, no preamble |
| `trace-forensics` | Trace analysis tasks | Identify missing tool call, minimal skill edit |

---

## Setup

```bash
cd /Users/tarunsingh/aiml/gen_ai/agent-skills-lab
uv sync
```

Configure `.env` (copy from `.env.example` and fill in your API key):

```env
# Recommended: Anthropic Sonnet 4.6 (best quality/cost tradeoff)
LLM_PROVIDER=anthropic
LLM_MODEL=claude-sonnet-4-6
JUDGE_MODEL=claude-sonnet-4-6
OPTIMIZER_MODEL=claude-sonnet-4-6
ANTHROPIC_API_KEY=your-key-here
SKILL_SELECTOR=tfidf

# Pricing (update to current rates before a study)
MODEL_INPUT_PRICE_PER_1M=3.0
MODEL_OUTPUT_PRICE_PER_1M=15.0
JUDGE_INPUT_PRICE_PER_1M=3.0
JUDGE_OUTPUT_PRICE_PER_1M=15.0
OPTIMIZER_INPUT_PRICE_PER_1M=3.0
OPTIMIZER_OUTPUT_PRICE_PER_1M=15.0
```

Verify everything is wired up before spending credits:

```bash
uv run pytest tests
uv run skilllab skills lint .claude/agents
```

---

## Running Experiments Step by Step

### Experiment 1 — Pilot Run (Cheapest, Start Here)

Run 2 tasks, 2 regimes only:

```bash
uv run skilllab benchmark run \
  --task-ids code_review_smell,math_solver_combinatorics \
  --regimes no-skill,retrieved-skill
```

What to check in the output:
- Are `success_rate` values above 0? If not, check `.env` and traces.
- Is `retrieved-skill` using fewer tokens than `full-library` would?
- Are the right skills being selected? (Look at `selected_skills` in trace.)

### Experiment 2 — Full Benchmark (All 9 Tasks × 3 Regimes)

```bash
uv run skilllab benchmark run
```

This runs 27 total agent calls (9 tasks × 3 regimes) plus 27 judge calls = 54 LLM calls total. Check `artifacts/runs/latest/summary.md` for results.

What to look for:
- `retrieved-skill` should have a better or equal `success_rate` vs `full-library`
- `retrieved-skill` should use fewer `avg_input_tokens` than `full-library`
- `no-skill` should have the lowest token count but also the lowest quality

### Experiment 3 — Ablation (Which Skill Matters Most?)

```bash
uv run skilllab benchmark run --ablate-skills
```

This removes one skill at a time from the full library and re-runs all tasks. It then prints a table showing which skill's removal hurt performance the most. The most critical skill appears at the top with the largest negative delta.

> **Why this matters**: Ablation tells you which skills are load-bearing versus decorative. A skill with no ablation impact can be removed or merged.

### Experiment 4 — Retrieval Breadth (How Many Skills Is Too Many?)

```bash
# Too few skills?
uv run skilllab benchmark run --regimes retrieved-skill --top-k-skills 1

# Just right?
uv run skilllab benchmark run --regimes retrieved-skill --top-k-skills 2

# Too many?
uv run skilllab benchmark run --regimes retrieved-skill --top-k-skills 4
```

Compare the three `summary.md` files. You want the smallest `top_k` that preserves quality.

### Experiment 5 — Skill Optimization (Improve a Failing Skill)

First, find a task where the agent failed. Then optimize the relevant skill:

```bash
# Single round
uv run skilllab skills optimize \
  --skill-path .claude/skills/math-solver/SKILL.md \
  --task-id math_solver_combinatorics \
  --interactive

# Multiple rounds (iterative improvement)
uv run skilllab skills optimize \
  --skill-path .claude/skills/math-solver/SKILL.md \
  --task-id math_solver_combinatorics \
  --iterations 3 \
  --interactive
```

What happens each round:
1. Agent runs the task without the skill (baseline trace).
2. Agent runs the task with the skill (comparison trace).
3. Optimizer LLM reads both traces and proposes a revision.
4. You approve or reject.
5. Old version is archived to `.claude/skills/<name>/_history/`.
6. Next round starts with the updated skill.

### Experiment 6 — Draft a New Skill

```bash
uv run skilllab skills draft \
  --name security-reviewer \
  --description "Use when a task asks to review code or configs for security vulnerabilities." \
  --brief "Guide the agent to check for OWASP top 10 issues, prefer concrete fix over vague risk."
```

Then test it immediately:

```bash
uv run skilllab benchmark run \
  --task-ids code_review_smell \
  --regimes no-skill,retrieved-skill
```

---

## Reading the Output

### summary.md

```
| Regime          | Success Rate | Avg Judge Score | Avg Input Tokens | Avg Cost (USD) | Median Latency (s) |
|-----------------|-------------|-----------------|------------------|----------------|--------------------|
| no-skill        | 0.44        | 0.61            | 4521             | 0.00312        | 5.8                |
| full-library    | 0.67        | 0.74            | 9840             | 0.00621        | 8.1                |
| retrieved-skill | 0.67        | 0.75            | 6530             | 0.00441        | 7.2                |
```

**How to read this:**
- `retrieved-skill` matches `full-library` on quality (0.67 / 0.75) — skills help.
- `retrieved-skill` uses 34% fewer tokens than `full-library` — retrieval saves context.
- `no-skill` is cheapest but least accurate — skills are worth it.
- `context_savings` section at the bottom of summary.md quantifies the token delta.

### Trace file

```json
{
  "task_id": "math_solver_combinatorics",
  "regime": "retrieved-skill",
  "selected_skills": ["math-solver"],
  "selected_skill_scores": {"math-solver": 14.2},
  "input_tokens": 1823,
  "tool_calls": 3,
  "passed": true,
  "judge_score": 0.87,
  "warnings": []
}
```

**How to read this:**
- `selected_skills` — which skills were injected (TF-IDF chose `math-solver`).
- `selected_skill_scores` — how confident the retrieval was (higher = better match).
- `passed: true` — judge approved the answer.
- `warnings: []` — no errors. If there are warnings, the agent failed mid-run.

### Ablation table

```
┌─────────────────┬────────────┬──────────┐
│ Dropped Skill   │ Success Δ  │ Judge Δ  │
├─────────────────┼────────────┼──────────┤
│ math-solver     │ -0.22      │ -0.18    │
│ debugging-guide │ -0.11      │ -0.09    │
│ general-reasoner│ 0.00       │ -0.02    │
└─────────────────┴────────────┴──────────┘
```

**How to read this:** `math-solver` removal caused a 22% drop in success rate — it is the most critical skill. `general-reasoner` removal had no impact — it is redundant for this task set and could be removed.

---

## Failure Modes and Fixes

| What You See | What It Means | What To Do |
|-------------|---------------|-----------|
| `AuthenticationError 401` | Wrong API key | Fix `ANTHROPIC_API_KEY` in `.env` |
| `credit balance too low` | No API credits | Add credits at console.anthropic.com |
| `model not found 404` | Wrong model name | Use `claude-sonnet-4-6` or `claude-haiku-4-5-20251001` |
| All regimes score 0 | Agent erroring out | Check `warnings` field in `results.json` |
| `retrieved-skill` scores worse than `full-library` | TF-IDF picking wrong skills | Check `selected_skills` in trace, improve skill descriptions |
| High tokens with low success | Skills too long or off-topic | Lint skills, trim body below 220 words |
| Judge always fails | Task too hard for model | Simplify task or upgrade model |

---

## Skill Versioning

Every time a skill is updated through `skills optimize` or `skills draft`, the previous version is archived automatically:

```
.claude/skills/
└── math-solver/
    ├── SKILL.md                            ← current version
    └── _history/
        ├── SKILL-iter01-20260316-120000.md
        ├── SKILL-iter02-20260316-121500.md
        └── SKILL-iter03-20260316-123000.md
```

To roll back, just copy the archived version back:

```bash
cp .claude/skills/math-solver/_history/SKILL-iter01-20260316-120000.md \
   .claude/skills/math-solver/SKILL.md
```

---

## Suggested Research Workflow (One Cycle)

```
1. Pick 1-2 tasks that represent your research question.
2. Run: benchmark run --task-ids X --regimes no-skill,retrieved-skill
3. Read summary.md — does retrieved-skill beat no-skill?
4. If yes: run --ablate-skills to find which skill is doing the work.
5. If no: read the failure trace, optimize the relevant skill.
6. Repeat steps 2-5 until retrieved-skill shows consistent lift.
7. Run full benchmark to confirm the improvement holds across all tasks.
8. Copy REPORT_TEMPLATE.md → artifacts/reports/ and fill in your findings.
9. Commit: revised skill files + one report. Skip raw run artifacts.
```

---

## File Reference

```
agent-skills-lab/
├── .env                        ← API keys, model names, pricing (never commit)
├── .env.example                ← Template for .env
├── .claude/skills/             ← Skill library (10 skills)
│   ├── math-solver/SKILL.md    ← one folder per skill
│   └── math-solver/_history/   ← per-skill version archive
├── data/
│   ├── tasks/default_tasks.json  ← 9 benchmark tasks
│   └── documents/              ← Local files the agent can search/read
├── src/agent_skills_lab/
│   ├── agent.py                ← LangGraph agent loop
│   ├── skills.py               ← TF-IDF skill loading and retrieval
│   ├── evaluation.py           ← LLM judge + deterministic checks
│   ├── optimizer.py            ← Skill drafting and revision
│   ├── metrics.py              ← Aggregation, ablation delta, summary rendering
│   └── cli.py                  ← `skilllab benchmark run`, `skills optimize`, etc.
├── artifacts/
│   ├── runs/latest/            ← Most recent benchmark results
│   └── skill_candidates/       ← Proposed skill revisions before approval
└── docs/
    ├── RUN_EXPERIMENTS.md      ← This file
    └── REPORT_TEMPLATE.md      ← Template for writing up findings
```
