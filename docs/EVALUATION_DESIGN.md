# Evaluation Design

This document explains the evaluation architecture of `agent-skills-lab`, why each component exists, and specifically why two enhancements were added after Experiments 01 and 02.

---

## The Core Problem with LLM-Only Evaluation

When you ask an LLM to judge an agent's answer, it gives you a quality score — but it cannot reliably answer structural questions like:

- Did the agent actually use the calculator, or did it estimate the answer?
- Did the skill retrieval select an irrelevant skill that contaminated the context?
- Did the agent call a tool it was explicitly told not to use?

These are process failures, not quality failures. An LLM judge scoring accuracy, completeness, and tool_use gives partial signal on process — but it is soft, inconsistent, and costs tokens every time. The right tool for structural questions is deterministic code.

This is the philosophy behind the two-layer evaluation design.

---

## Two-Layer Evaluation

Every agent run is evaluated by two independent layers that run in sequence:

```
Agent answer + tool trace + selected skills
          │
          ▼
┌─────────────────────────────────────────┐
│  Layer 1: Deterministic checks          │  ← zero LLM cost, always consistent
│                                         │
│  • JSON validity and required keys      │
│  • Word count enforcement               │
│  • YAML frontmatter presence            │
│  • Required tool calls in trace         │  ← NEW: process goal grader
│  • Forbidden tool calls not in trace    │  ← NEW: process goal grader
│  • Skill precision (no wrong skills)    │  ← NEW: negative control
└─────────────────────────────────────────┘
          │ issues list
          ▼
┌─────────────────────────────────────────┐
│  Layer 2: LLM judge scoring             │  ← one model call per run
│                                         │
│  • accuracy (60%)                       │
│  • completeness (25%)                   │
│  • tool_use (15%)                       │
│  • passed (boolean)                     │
│  • rationale (string)                   │
└─────────────────────────────────────────┘
          │
          ▼
   overall_score = weighted sum − 0.20 if any deterministic issues
   passed = LLM says true AND zero deterministic issues
```

**Any deterministic issue applies a −0.20 penalty to the score** regardless of how well the LLM judge rates the answer content. A fluent answer that missed a required tool call or triggered the wrong skill is penalised even if the text looks correct.

---

## Enhancement 1: Process Goal Graders

### What problem this solves

In Experiment 01, `math_solver_combinatorics` allowed the agent to reason through combinatorics mentally and return the right answer without ever calling `calculator`. The judge scored it well because the answer was correct. **But the skill's entire purpose is to enforce calculator use** — if the agent can bypass it, we are not testing the skill at all.

Similarly, `general_reasoning_tradeoff` is a pure reasoning task. In Experiment 01, the no-skill agent called 15 tools trying to search for external information on a self-contained question. We caught this in the trace but had no metric for it. There was no automatic signal that the agent over-called tools on a task where tools should not be used.

### How it works

Two new fields on `BenchmarkTask`:

```json
"required_tool_calls": ["calculator"],
"forbidden_tool_calls": ["calculator", "search_documents"]
```

`required_tool_calls` — tool names that must appear at least once in the trace. If missing, a `[process]` deterministic issue is raised and the score is penalised.

`forbidden_tool_calls` — tool names that must not appear in the trace. If present, a `[process]` issue is raised. Used for pure reasoning tasks where tool use indicates the agent lost track of what the task requires.

### Which tasks use these

| Task | Required | Forbidden | Why |
|------|----------|-----------|-----|
| `math_solver_combinatorics` | `calculator` | — | Skill enforces calculator use; bypassing it is a skill failure |
| `data_analysis_summary` | `calculator` | — | Statistics task explicitly instructs calculator use |
| `pricing_audit_root_cause` | `calculator` | — | Pricing skill requires verified arithmetic |
| `context_optimization` | `calculator` | — | Token delta computation requires arithmetic |
| `regime_recommendation` | `search_documents` | — | Agent must read local benchmark results, not guess |
| `skill_draft_pricing` | `read_document` | — | Agent must read authoring principles, not invent them |
| `general_reasoning_tradeoff` | — | `calculator`, `search_documents`, `read_document` | Pure reasoning; tool use is a mistake |
| `negative_control_reasoning_no_math` | — | `calculator`, `search_documents` | Reasoning task; no computation needed |
| `negative_control_code_no_math` | — | `calculator` | Code review; math tools are off-domain |

### New metric in summary

`process_goal_pass_rate` — fraction of runs where no process issues were detected. This appears in every benchmark summary table next to `success_rate`.

A regime with high `success_rate` but low `process_goal_pass_rate` means agents are getting right answers through the wrong methods — the skill is not actually controlling behaviour.

---

## Enhancement 2: Negative Controls and Skill Precision

### What problem this solves

In Experiment 01, TF-IDF selected `debugging-guide` as the second skill for `skill_draft_pricing`. The task asks the agent to draft a pricing skill — nothing to do with debugging. The selection happened because `debugging-guide`'s description shares vocabulary with "trace", which also appears in "pricing trace" in the task description.

This caused silent contamination: an irrelevant skill was injected into the agent's context. The task still scored 0.75 because `skill-author` (the correct skill) was also injected. But we had **no metric that showed retrieval had misfired**. The problem was invisible unless you manually inspected every trace.

Without a precision metric, you cannot distinguish:
- "Retrieved-skill scored 0.75 because the right skills were selected" from
- "Retrieved-skill scored 0.75 despite selecting a wrong skill — the correct skill carried it"

These are very different situations. The first means your retrieval system works. The second means it's getting lucky.

### How it works

One new field on `BenchmarkTask`:

```json
"should_not_select_skills": ["debugging-guide", "math-solver"]
```

A list of skill names that must not appear in `selected_skills` for this run. If any do, a `[skill-precision]` deterministic issue is raised.

### Three dedicated negative control tasks

Three new tasks are specifically designed to test skill selection boundaries — not task success:

| Task | Tests that... |
|------|--------------|
| `negative_control_reasoning_no_math` | A startup tradeoff question does not trigger `math-solver`, `data-analyst`, or `pricing-auditor` |
| `negative_control_math_no_debug` | A Little's Law computation does not trigger `debugging-guide` or `code-reviewer` |
| `negative_control_code_no_math` | A SQL injection code review does not trigger `math-solver`, `data-analyst`, or `benchmark-strategist` |

These tasks also use `forbidden_tool_calls` to verify the agent does not drift into off-domain tools. A negative control task passes when the right skill is selected (or no skill), the wrong skills are absent, and the answer is correct — all three conditions must hold.

### New metric in summary

`skill_precision` — fraction of runs where no wrong-skill-selection issues were detected. A value of 1.00 means TF-IDF never selected a forbidden skill for any task. A value below 1.00 tells you retrieval is misfiring on specific task-skill vocabulary boundaries.

**Why this matters for retrieval improvement:** `skill_precision` directly measures the TF-IDF selector quality, independently of whether the agent succeeds at the task. You can improve skill descriptions and immediately see `skill_precision` move — without needing task success to change as a proxy.

---

## What triggered these enhancements

Both enhancements were motivated by specific failures observed in Experiments 01 and 02 that the existing metrics could not capture:

| Observed failure | Was visible in metrics? | Now detected by |
|-----------------|------------------------|-----------------|
| Agent solved math task without calculator (Exp 01) | ❌ No — judge rewarded correct answer | `required_tool_calls` → `[process]` issue |
| No-skill agent used 15 tools on reasoning task (Exp 01) | ⚠️ Partially — tool count was high, score was 0 | `forbidden_tool_calls` → `[process]` issue |
| `debugging-guide` selected for `skill_draft_pricing` (Exp 01) | ❌ No — buried in trace, not in summary | `should_not_select_skills` → `[skill-precision]` issue + `skill_precision` metric |
| `data-analyst` caused calculator loop / step exhaustion (Exp 01) | ⚠️ Partially — warnings field caught it | `required_tool_calls` confirms tool was used; step exhaustion still in warnings |

---

## The updated summary table

Every benchmark run now produces a summary with two new columns:

```
| Regime          | Success | Judge | Process Goal | Skill Precision | Tokens | Cost   | Latency | Tools |
|-----------------|---------|-------|:------------:|:---------------:|--------|--------|---------|-------|
| no-skill        | 0.44    | 0.69  | 0.78         | 1.00            | 7585   | 0.0020 | 20.1    | 7.11  |
| full-library    | 0.56    | 0.73  | 0.89         | 0.78            | 11710  | 0.0024 | 16.8    | 5.67  |
| retrieved-skill | 0.56    | 0.72  | 0.89         | 0.89            | 7629   | 0.0019 | 21.3    | 6.00  |
```

Reading the new columns:
- `process_goal_pass_rate`: `retrieved-skill` at 0.89 means 11% of runs failed a required/forbidden tool check — the skill is not fully controlling agent behaviour yet.
- `skill_precision`: `full-library` at 0.78 means 22% of runs had at least one wrong skill injected — full library injection is less precise than retrieval even though it improves judge score.

---

## Grounded in OpenAI's eval skills framework

These enhancements directly implement two of the four success categories described in OpenAI's eval skills methodology:

| OpenAI category | This lab |
|----------------|---------|
| Outcome goals | `success_rate`, `avg_judge_score` |
| **Process goals** | `required_tool_calls`, `forbidden_tool_calls`, `process_goal_pass_rate` ← **new** |
| Style goals | `required_json_keys`, `max_words`, YAML frontmatter check |
| Efficiency goals | `avg_tool_calls`, `cost_usd`, `latency_seconds` |
| **Negative controls** | `should_not_select_skills`, `skill_precision`, 3 dedicated negative control tasks ← **new** |

The third OpenAI category not yet implemented (thrashing detection as a rate) is partially covered by existing `avg_tool_calls` and the `warnings` field capturing `MAX_AGENT_STEPS` hits.

---

## References

- **OpenAI — Testing Agent Skills Systematically with Evals**: The primary source for the process goal and negative control design decisions in this document. Describes the four success categories (outcome, process, style, efficiency), the four-phase validation pipeline, and the use of deterministic graders before LLM-assisted rubric scoring.
  https://developers.openai.com/blog/eval-skills

- **Anthropic Claude Code — Sub-agents**: Documents the `.claude/skills/` convention, YAML frontmatter format, and the context-preservation rationale that shapes the skill structure in this lab.
  https://docs.anthropic.com/en/docs/claude-code/sub-agents

- **AgentBench**: Motivates measuring task success on real tasks rather than static prompt quality — the basis for the benchmark-first evaluation design.
  https://arxiv.org/abs/2308.03688
