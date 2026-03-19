# Experiment Report — Full Benchmark Run 01

## Metadata

- Date: 2026-03-16
- Researcher: Tarun Singh
- Provider: Anthropic
- Agent model: claude-sonnet-4-6
- Judge model: claude-sonnet-4-6
- Optimizer model: claude-sonnet-4-6
- Skill selector: tfidf
- Pricing assumptions: $3.00 input / $15.00 output per 1M tokens (Sonnet 4.6)
- Task IDs: regime_recommendation, pricing_audit_root_cause, context_optimization, skill_draft_pricing, code_review_smell, data_analysis_summary, general_reasoning_tradeoff, math_solver_combinatorics, debugging_root_cause
- Regimes: no-skill, full-library, retrieved-skill
- Top-k skills: 2
- Run artifact: `artifacts/runs/run-20260316-214433/`

---

## Question

Does injecting skills into the agent's context improve task quality and success rate compared to a skill-free baseline? Does TF-IDF skill retrieval preserve quality while reducing token usage versus injecting the full skill library?

---

## Setup

- Skills: 10 skills in `.claude/skills/` covering benchmark analysis, pricing, code review, data analysis, math, debugging, reasoning, skill authoring, reporting, and trace forensics
- Tasks: 9 tasks across diverse domains (benchmark strategy, pricing, stats, code review, debugging, math, reasoning, skill drafting)
- Skill selector: TF-IDF (first run using this selector — previous runs used heuristic)
- No environment or quota limits encountered during this run

---

## Summary Metrics

| Regime | Success Rate | Avg Judge Score | Avg Input Tokens | Avg Output Tokens | Avg Cost (USD) | Median Latency (s) | Avg Tool Calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| no-skill | 0.00 | 0.69 | 7585 | 1056 | 0.00201 | 20.16 | 7.11 |
| full-library | 0.00 | 0.70 | 11710 | 725 | 0.00239 | 16.85 | 5.67 |
| retrieved-skill | 0.00 | 0.69 | 7629 | 838 | 0.00185 | 21.35 | 6.00 |

---

## Derived Comparisons

- **Skill lift (full-library vs no-skill):** +0.01 judge score (marginal quality gain)
- **Skill lift (retrieved-skill vs no-skill):** 0.00 judge score (no aggregate lift — masks task-level variation, see Trace Observations)
- **Context savings of retrieved-skill vs full-library:** −4,081 avg input tokens (−34.8%)
- **Tool-call delta (retrieved-skill vs no-skill):** −1.11 avg tool calls per task (retrieved-skill is more efficient)
- **Tool-call delta (full-library vs no-skill):** −1.44 avg tool calls per task (full library most efficient on tools)
- **Cost delta (retrieved-skill vs full-library):** −$0.00054 per task (−22.6% cheaper)
- **Cost delta (retrieved-skill vs no-skill):** −$0.00016 per task (−8.0% cheaper despite similar token counts — lower output tokens)
- **Latency: full-library was fastest** (16.85s) despite having the most input tokens — agent resolved tasks with fewer tool-call loops

---

## Per-Task Score Breakdown

| Task | no-skill | full-library | retrieved-skill | Notable |
|------|:--------:|:------------:|:---------------:|---------|
| regime_recommendation | 0.80 | 0.80 | 0.80 | Consistent — no skill effect |
| pricing_audit_root_cause | 0.74 | 0.74 | 0.74 | Consistent — no skill effect |
| context_optimization | 0.80 | 0.78 | 0.80 | full-library slightly worse |
| skill_draft_pricing | 0.75 | 0.75 | 0.75 | Consistent |
| code_review_smell | 0.77 | **0.80** | **0.80** | Skills +0.03 |
| data_analysis_summary | **0.75** | 0.05 | 0.00 | ⚠ Skills badly hurt this task |
| general_reasoning_tradeoff | 0.00 | **0.80** | **0.80** | ✓ Skills +0.80 — biggest win |
| math_solver_combinatorics | 0.80 | 0.80 | 0.80 | Consistent |
| debugging_root_cause | 0.80 | 0.80 | 0.72 | retrieved-skill slightly worse |

---

## Trace Observations

**1. `general_reasoning_tradeoff` / `no-skill` — catastrophic tool misuse**

The no-skill agent hit the maximum agent step limit (8 steps) while still attempting tool calls on a pure reasoning task. It made 15 tool calls searching for external information that was not needed — the task required only structured reasoning from the question itself. Score: 0.00.

With full-library and retrieved-skill, the `general-reasoner` skill was injected, which includes the rule: *"Do not use tool calls when the answer follows entirely from reasoning."* Both skill regimes scored 0.80 using 0 tool calls. This is the clearest evidence in this run that skills can prevent harmful agent behaviour, not just improve quality.

**2. `data_analysis_summary` / `full-library` and `retrieved-skill` — skill-induced loop failure**

The no-skill agent computed the statistics correctly (score 0.75, 16 tool calls). However, both skill regimes hit the max step limit and never returned a final JSON answer, scoring 0.05 and 0.00 respectively. The `data-analyst` skill instructs the agent to use `calculator` for every arithmetic step, which caused excessive tool-call loops when Sonnet 4.6 decomposed the standard deviation into many sub-calculations. The agent ran out of steps before producing the final answer.

This is an example of a skill that is too prescriptive for the model's natural behaviour — the rule "use calculator for every arithmetic step" should be softened to "use calculator for final values."

**3. `skill_draft_pricing` / `retrieved-skill` — TF-IDF retrieval mismatch**

TF-IDF selected `skill-author` and `debugging-guide` for this task. `skill-author` is correct. `debugging-guide` is irrelevant (the task is about drafting a skill, not debugging). Despite the mismatch, the agent still scored 0.75 (matching other regimes) because `skill-author` was sufficient. However, token usage was the lowest of any skill task (4,963 tokens, 4 tool calls), suggesting the agent stayed on-task efficiently. The TF-IDF retrieval needs skill descriptions tuned — `debugging-guide`'s description shares vocabulary with "trace" which overlaps with "pricing trace" in the task.

**4. `debugging_root_cause` / `retrieved-skill` — minor score drop**

Retrieved-skill selected `debugging-guide` and `code-reviewer` (reasonable choices). Score was 0.72 vs 0.80 for no-skill. The judge rationale confirmed the answer was correct but added an unsolicited code style comment not requested by the task — likely a side-effect of `code-reviewer` being injected. The extra content may have diluted completeness scoring.

**5. Full-library output tokens consistently lower**

Full-library averaged 725 output tokens vs 1,056 for no-skill and 838 for retrieved-skill. The full skill library appears to constrain response verbosity — multiple skills instruct "return JSON only with no preamble." This may explain why full-library was faster despite more input tokens.

---

## Failure Analysis

**All 27 runs returned `passed = False`.** No task achieved a passing verdict. Analysis of why:

The judge's `passed: true` requires satisfying rubric criteria AND having no deterministic issues. Reviewing traces, the most common failure mode is the agent returning answers slightly off from rubric language — the judge scores accuracy at 0.75–0.80 but does not flip `passed` to true. This suggests the judge threshold is strict and the rubric criteria need softening, or the `reference_answer` descriptions need to be broader to allow equivalent correct answers.

**3 max-step warnings:**

| Task | Regime | Root Cause | Impact |
|------|--------|-----------|--------|
| `data_analysis_summary` | full-library | `data-analyst` skill triggered excessive calculator calls for stddev sub-steps | Score dropped from 0.75 → 0.05 |
| `data_analysis_summary` | retrieved-skill | Same cause | Score dropped from 0.75 → 0.00 |
| `general_reasoning_tradeoff` | no-skill | No skill to prevent tool use on a pure-reasoning task | Score 0.00 |

---

## Decision

**Keep:**
- `general-reasoner` skill — demonstrated +0.80 lift on `general_reasoning_tradeoff`. Most impactful skill in this run.
- `code-reviewer` skill — +0.03 lift on `code_review_smell`, consistent across regimes.
- TF-IDF retrieval — 34.8% token savings vs full-library with matched quality on most tasks.
- Full benchmark structure — 9 diverse tasks successfully stress-tested the skill library.

**Edit:**
- `data-analyst` skill — soften "use calculator for every arithmetic step" to "use calculator for final computed values." The current rule is causing agent step exhaustion on multi-step statistics tasks.
- `debugging-guide` skill description — too much vocabulary overlap with "trace." Rewrite description to de-emphasize "trace" so TF-IDF does not select it for pricing-trace tasks.
- `MAX_AGENT_STEPS` — raise from 8 to 12 in `.env` to give the agent room on computation-heavy tasks without hitting the limit.
- Task rubrics — broaden rubric phrasing to reduce false negatives. The judge is currently strict on exact phrasing. Several 0.75–0.80 answers appear correct but are not passing.

**Remove:**
- Nothing — all skills showed value on at least one task or need a targeted edit rather than removal.

---

## Next Experiment

**Experiment 02: Fix `data-analyst` and re-run `data_analysis_summary`**

1. Edit `data-analyst` skill — change the calculator rule as described above.
2. Run targeted benchmark: `--task-ids data_analysis_summary --regimes no-skill,retrieved-skill`
3. Verify that retrieved-skill now matches or exceeds no-skill (0.75) without hitting the step limit.
4. If confirmed, run full benchmark again to check that the fix does not regress other tasks.

This is the smallest experiment that directly tests the skill edit described above. It also validates the optimization loop end-to-end on a task with a known failure mode.

```bash
uv run skilllab skills optimize \
  --skill-path .claude/skills/data-analyst/SKILL.md \
  --task-id data_analysis_summary \
  --interactive
```
