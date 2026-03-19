# Skill Optimization

This document explains how skill optimization works in `agent-skills-lab` — what ground truth is, how the judge evaluates answers, and how the closed-loop optimization workflow improves skills from real agent traces.

---

## What Is Ground Truth?

Every task in `data/tasks/default_tasks.json` carries two ground truth components that together define the "happy path" — what a correct, complete answer looks like.

### 1. `reference_answer`

A prose description of what the ideal answer contains. This is not the exact string the agent must produce — it describes the key facts, values, and reasoning a correct answer should include.

Example:

```json
"reference_answer": "retrieved-skill is the best rollout candidate because it has
the highest success rate at 0.84 while also reducing input tokens and latency
relative to full-library. Evidence should mention 7480 vs 10440 input tokens
and 17.1s vs 22.8s latency. Risks should mention retrieval mistakes or selector
complexity."
```

### 2. `rubric`

A list of specific, checkable criteria the answer must satisfy. Each bullet is one pass/fail condition the judge evaluates independently.

Example:

```json
"rubric": [
  "Recommendation matches the benchmark table.",
  "Justification prioritizes success first and uses latency or token cost as tie-breakers.",
  "The response is valid JSON with the required keys."
]
```

### Why both?

The `reference_answer` gives the judge a sense of the correct facts and reasoning. The `rubric` makes evaluation consistent and specific — the judge cannot award a high score for a fluent-sounding but incorrect answer if the rubric criteria are not met. Together they prevent the two most common evaluation failures: over-rewarding confident-sounding wrong answers and under-rewarding correct answers that are phrased differently.

---

## How the Judge Works

Every agent run is evaluated by a **separate LLM call** in `evaluation.py`. The judge is independent of the agent — it never sees the skill that was injected, only the task, the reference answer, the rubric, the tool calls made, and the candidate answer.

### Two-layer evaluation

```
Agent answer
     │
     ▼
┌────────────────────────────────────┐
│  Layer 1: Deterministic checks     │  ← pure Python, no LLM
│                                    │
│  • Is the JSON valid?              │
│  • Are all required keys present?  │
│  • Is word count under the limit?  │
│  • Does it start with YAML if req? │
└────────────────────────────────────┘
     │ issues list (may be empty)
     ▼
┌────────────────────────────────────┐
│  Layer 2: LLM judge scoring        │  ← real model call
│                                    │
│  Inputs:                           │
│    task.user_request               │
│    task.reference_answer           │
│    task.rubric                     │
│    tool calls made by the agent    │
│    candidate answer                │
│                                    │
│  Outputs:                          │
│    accuracy      (0–1)             │
│    completeness  (0–1)             │
│    tool_use      (0–1)             │
│    passed        (bool)            │
│    rationale     (string)          │
└────────────────────────────────────┘
```

### Scoring formula

```python
overall_score = (accuracy * 0.60) + (completeness * 0.25) + (tool_use * 0.15)

# Mechanical failures carry a penalty regardless of LLM score
if deterministic_issues:
    overall_score = max(0.0, overall_score - 0.20)
```

| Dimension | Weight | What It Checks |
|-----------|--------|----------------|
| `accuracy` | 60% | Are the facts, values, and reasoning correct against the reference? |
| `completeness` | 25% | Did the answer address every part of the task? |
| `tool_use` | 15% | Did the agent use tools when it should have, and avoid them when it shouldn't? |
| Deterministic penalty | −0.20 | Applied if JSON is invalid, keys are missing, or word count is exceeded |

### `passed` verdict

`passed = True` only when **both** conditions hold:

1. The LLM judge returns `"passed": true`
2. There are zero deterministic issues

A fluent, well-reasoned answer that returns malformed JSON fails. A technically correct answer that is missing a required JSON key also fails. Both conditions must be satisfied.

---

## The Happy Path

The happy path is the sequence of events that leads to `passed = True`:

```
Agent receives task + correct skill context
         │
         ▼
Agent calls the right tools in the right order
         │
         ▼
Agent produces a valid answer that matches the rubric criteria
         │
         ▼
Deterministic checks pass (valid JSON, all keys, word count ok)
         │
         ▼
LLM judge scores accuracy ≥ 0.7, completeness ≥ 0.7, tool_use ≥ 0.5
         │
         ▼
Judge returns passed: true
         │
         ▼
passed = True  ✓
```

When the agent deviates — wrong tools, missing keys, hallucinated values, incomplete reasoning — the judge rationale records exactly what was missing. That rationale becomes the raw material for skill revision.

---

## The Skill Optimization Workflow

### Before: Open Loop (old behaviour)

The optimizer proposed a revision based on traces, but never verified whether the revision actually improved performance. The human was asked to approve without evidence.

```
Run baseline ──► Judge ──► Run with skill ──► Judge
     │                           │
     └───────── Optimizer ───────┘
                    │
                    ▼
              Propose revision
                    │
                    ▼
         Human approves blindly ──► Write skill
```

### After: Closed Loop (current behaviour)

The optimizer proposes a revision, then the system **automatically runs the task with the revised skill and judges it**. The human sees a three-way comparison before deciding.

```
Run baseline ──► Judge
     │
     ▼
Run with current skill ──► Judge
     │
     ▼
Optimizer proposes revision
     │
     ▼
Run with REVISED skill ──► Judge   ← new step
     │
     ▼
Three-way comparison table shown to human
     │
     ▼
Human sees score delta ──► Approves or rejects
     │
     ▼
Write skill (or stop)
```

### What the human sees before deciding

```
┌────────────────────────────────────────────────────────────────────────────┐
│                     Skill Revision Evaluation                              │
├───────────────────────────┬───────┬────────┬────────┬──────────────────────┤
│ Run                       │ Score │ Passed │ Tools  │ Judge Rationale      │
├───────────────────────────┼───────┼────────┼────────┼──────────────────────┤
│ no-skill (baseline)       │ 0.41  │ ✗ fail │ 3      │ Missed unit norm...  │
│ current skill (math-solv) │ 0.63  │ ✗ fail │ 4      │ Skipped intermedi... │
│ revised skill (candidate) │ 0.84  │ ✓ pass │ 5      │ Correct formula a... │
└───────────────────────────┴───────┴────────┴────────┴──────────────────────┘

Score delta (revised vs current): +0.21
Apply the revision to .claude/skills/math-solver/SKILL.md? [y/N]
```

The decision is now evidence-based:
- A positive delta means the revision improved the skill — safe to apply.
- A negative delta means the revision made things worse — reject it.
- A zero delta with `passed` flipping from `✗` to `✓` is still a win — apply it.

---

## Multi-Iteration Optimization

Run `--iterations N` to chain multiple optimize-revise cycles. Each iteration starts with the skill written by the previous one:

```bash
uv run skilllab skills optimize \
  --skill-path .claude/skills/math-solver/SKILL.md \
  --task-id math_solver_combinatorics \
  --iterations 3 \
  --interactive
```

Per iteration:

```
Iteration 1: baseline(0.41) → current(0.63) → revised(0.84) → delta +0.21 → apply
Iteration 2: baseline(0.41) → current(0.84) → revised(0.87) → delta +0.03 → apply
Iteration 3: baseline(0.41) → current(0.87) → revised(0.86) → delta -0.01 → reject, stop
```

Stopping early (rejecting) is encouraged when the delta turns negative — the skill has converged.

### Versioning

Every time a revision is applied, the previous `SKILL.md` is archived automatically:

```
.claude/skills/math-solver/
├── SKILL.md                             ← current (iteration 2)
└── _history/
    ├── SKILL-iter01-20260316-120000.md  ← version before iteration 1
    └── SKILL-iter02-20260316-121500.md  ← version before iteration 2
```

To roll back to any version:

```bash
cp .claude/skills/math-solver/_history/SKILL-iter01-20260316-120000.md \
   .claude/skills/math-solver/SKILL.md
```

---

## The Generate → Evaluate → Refine Loop

### What this pattern is

"Generate → Evaluate → Refine" is a general optimization loop where:
1. A system **generates** an output
2. A judge or metric **evaluates** the quality of that output
3. The evaluation signal is used to **refine** the thing that generated the output

In most AI systems this loop optimizes the **output** — you generate a response, evaluate it, and regenerate a better one. Here it works differently: **the thing being optimized is the skill itself** — the prompt that instructs the agent. The agent's task answer is the measurement instrument, not the end product.

```
What gets optimized:   SKILL (the instruction prompt)
What gets measured:    Agent task answer quality
```

This makes it a form of **prompt optimization**, directly analogous to TextGrad and DSPy — systems that use output quality signals to iteratively improve the prompts driving the model.

---

### How it maps to this codebase

Each iteration of `skills optimize` runs the loop once:

```
┌──────────────────────────────────────────────────────────────────────┐
│                                                                      │
│   GENERATE                                                           │
│   ─────────                                                          │
│   agent.run_task(regime="no-skill")      → baseline answer + trace  │
│   agent.run_task(override_skills=[skill]) → skilled answer + trace  │
│                                                                      │
│         │                                                            │
│         ▼                                                            │
│   EVALUATE                                                           │
│   ────────                                                           │
│   judge_answer(baseline)  → score, rationale, deterministic issues  │
│   judge_answer(skilled)   → score, rationale, deterministic issues  │
│                                                                      │
│         │  judge rationale is the gradient signal                   │
│         ▼                                                            │
│   REFINE                                                             │
│   ───────                                                            │
│   propose_skill_revision(baseline_trace, skilled_trace, rationale)  │
│       → revised SKILL.md                                            │
│                                                                      │
│         │                                                            │
│         ▼                                                            │
│   VERIFY  (closed feedback loop added in this lab)                  │
│   ───────                                                            │
│   agent.run_task(override_skills=[revised_skill])                   │
│   judge_answer(revised_run) → score delta vs current skill          │
│                                                                      │
└──────────────────────────────────────────────────────────────────────┘
            ↑
            └─── apply revised skill, start next iteration
```

**The gradient signal is the judge rationale.** When `propose_skill_revision` is called, it receives:

```python
f"No-skill judge rationale: {baseline_run.judge.rationale}"
f"Single-skill judge rationale: {skilled_run.judge.rationale}"
```

The optimizer LLM reads these rationale strings — *"missed the unit normalization step"*, *"agent skipped the calculator and estimated the result"* — and translates them directly into a targeted skill rule. The rationale is natural-language feedback that tells the optimizer exactly what behaviour was missing. This is the same principle as TextGrad (2024): use textual feedback as a gradient to update the prompt.

---

### Why two runs (no-skill and with-skill) instead of one

Running both the baseline and the skilled run gives the optimizer a **contrastive signal**:

| Signal | What it reveals |
|--------|----------------|
| No-skill trace | What the model does naturally — which behaviours are absent without guidance |
| Skilled trace | Which rules in the skill are working and which are still failing |
| Delta between them | Whether the skill is having any effect at all |

If the optimizer only saw the skilled trace, it could not distinguish "the skill is wrong" from "the task is hard". By comparing to the baseline, it knows exactly which behaviours the skill failed to induce.

---

### The human-in-the-loop role

Standard prompt optimization loops (DSPy, TextGrad) run fully automatically — the loop iterates until a metric threshold is hit. This lab keeps a human in the loop for one reason: **the optimizer cannot verify convergence without running another expensive benchmark run**.

The verify step (running the revised skill and showing the comparison table) partially closes this gap — the human sees a score delta before deciding to apply. But the human's judgment is still needed for:

- **Semantic review**: Is the proposed rule change actually good, or did the optimizer find a brittle shortcut?
- **Scope check**: Did the optimizer over-generalize (added too many rules) or under-generalize (fixed the symptom, not the cause)?
- **Stop decision**: Is a +0.01 delta worth another iteration at $0.00037 optimizer cost?

```
Automated:  generate → evaluate → propose revision → verify (score delta)
Human:      review candidate diff → approve/reject → decide to continue
```

The dry-run mode (`--dry-run`) makes this explicit — the loop pauses after each iteration, shows the table, and waits for a human signal before applying.

---

### How this compares to related work

| System | What gets refined | Evaluation signal | Human in loop? |
|--------|------------------|-------------------|:--------------:|
| **TextGrad** | Prompt / system message | LLM textual feedback | No |
| **DSPy** | Prompt / few-shot examples | Task metric (exact match, F1) | No |
| **OPRO** | Prompt | Task score | No |
| **This lab** | Skill (Claude Code prompt) | LLM judge rationale + deterministic checks | Yes (verify step) |

The key difference from TextGrad: this lab uses a **structured judge** (accuracy × 0.6 + completeness × 0.25 + tool_use × 0.15 + deterministic penalties) rather than free-form LLM feedback. The deterministic layer means the optimization signal is partially grounded — a skill that produces correct output but skips required tools is still penalised regardless of how the LLM judge scores the text.

The key difference from DSPy: this lab optimizes a **natural-language instruction file** (the skill), not a parameterized prompt template. The skill can be read, understood, and manually edited by a human at any point — there are no opaque learned parameters.

---

### What convergence looks like in practice

From Experiment 02 (`data-analyst`, 3 iterations):

```
Iteration 1: current(0.74) → revised(0.72)  delta −0.02  (optimizer overshot, added 4 rules)
Iteration 2: current(0.75) → revised(0.75)  delta  0.00  (rules absorbed, stabilising)
Iteration 3: current(0.73) → revised(0.74)  delta +0.01  (surgical addition of 1 rule)
```

The score plateau and diminishing delta are the convergence signal — the skill has learned the missing behaviours and further changes are noise. The rule additions across iterations follow the same pattern as gradient descent step sizes: large correction early, smaller corrections as the optimum is approached.

**Practical stopping criterion:** stop when `abs(delta) < 0.02` for two consecutive iterations. At that point the skill has converged and further LLM optimizer calls produce marginal or negative returns.

---

The optimizer (`optimizer.py`) makes a single LLM call with:

| Input | What it provides |
|-------|-----------------|
| Current skill text | What the skill currently says |
| Task request | What the agent was asked to do |
| No-skill trace: answer + tool calls + judge rationale | What the agent did without any skill guidance |
| Current-skill trace: answer + tool calls + judge rationale | What the agent did with the skill — and where it still fell short |

The optimizer is constrained to make **the smallest possible change** that addresses the failure. Constraints passed to it:

- Preserve Claude Code frontmatter format
- Keep the skill concise
- Do not turn it into a giant checklist
- Name the missing behavior explicitly from the trace
- Return markdown only

This mirrors how human prompt engineers fix prompts: look at what failed, add one targeted rule, re-test.

---

## What a Skill Revision Looks Like

**Before** (math-solver rule was vague):

```markdown
- Use calculator for intermediate steps.
```

**After** (trace showed agent was skipping factorial decomposition):

```markdown
- For combinations, compute as a product of descending integers divided by k
  factorial since calculator handles arithmetic: e.g. C(10,3) = 10*9*8 / (3*2*1).
- Use calculator for every arithmetic step, not just the final result.
```

The revision is surgical. One behavior was missing from the trace — the optimizer added exactly that behavior. The skill did not grow into a checklist.

---

## Running the Full Optimization Command

```bash
# Single iteration with verification
uv run skilllab skills optimize \
  --skill-path .claude/skills/pricing-auditor/SKILL.md \
  --task-id pricing_audit_root_cause \
  --interactive

# Three iterations with verification at each step
uv run skilllab skills optimize \
  --skill-path .claude/skills/pricing-auditor/SKILL.md \
  --task-id pricing_audit_root_cause \
  --iterations 3 \
  --interactive

# Non-interactive: auto-applies every revision (use with care)
uv run skilllab skills optimize \
  --skill-path .claude/skills/pricing-auditor/SKILL.md \
  --task-id pricing_audit_root_cause \
  --no-interactive \
  --iterations 3
```

---

## LLM Calls Per Optimization Iteration

Each iteration makes **5 LLM calls**:

| Call | Model Role | Purpose |
|------|-----------|---------|
| 1 | Agent | Run task with no skill (baseline) |
| 2 | Judge | Score the baseline answer |
| 3 | Agent | Run task with current skill |
| 4 | Judge | Score the current-skill answer |
| 5 | Optimizer | Propose revision from both traces |
| 6 | Agent | Run task with revised skill (verification) |
| 7 | Judge | Score the revised answer |

Total: **7 calls per iteration**. For 3 iterations: 21 LLM calls. Plan your budget accordingly.
