# Self-Improving Agent Systems: Motivation, Research, and Implementation

## Why This Exists

Building a capable agent for a specific task is hard. You write a system prompt, pick tools, run it, look at the failures, rewrite something, and repeat. This loop is slow, manual, and opaque — the changes that actually matter are rarely obvious from a failed output alone.

The deeper problem: **an agent is not a single thing you tune.** It is a composition of many design choices made simultaneously — what instructions it carries, how it selects context, which tools it calls and in what order, how it structures intermediate reasoning, how it handles edge cases. Improving one dimension in isolation may not move the metric you care about. And knowing *which* dimension to change requires understanding why the agent failed, not just that it did.

This project exists to answer a concrete question: **can a system evaluate its own agent configurations, identify what is holding performance back, generate better alternatives, and iterate — without a human in the loop for each step?**

That is the self-improving agent problem. The goal is not to build a smarter model. It is to build a system that, given a task and an evaluation signal, autonomously searches for a better agent configuration than the one it started with. The human defines the task and the success criterion. The system does the search.

### Why this matters beyond the academic literature

Every team deploying agents in production faces the same hidden cost: the engineering time spent manually tuning agent behavior. A prompt is tweaked, deployed, found wanting, tweaked again. There is no systematic feedback loop. There is no version control for agent quality. There is no way to know whether a change actually helped or just looked like it helped on the two examples you tested.

A self-improving agent system makes this process:
- **Reproducible** — every configuration is evaluated on the same benchmark, not spot-checked on ad-hoc examples
- **Systematic** — multiple candidate configurations are generated and evaluated in parallel, not one at a time
- **Traceable** — every iteration is logged with the score it achieved and the reasoning behind it
- **Convergent** — the loop stops when improvement stalls or the target is met, not when a human gets tired

### What this project contributes

This lab has an evaluation harness — deterministic checks, an LLM judge, structured traces, cost tracking — that was built to measure whether agent configurations improve task performance. That infrastructure is the hardest part of any self-improving agent system, and it already exists here.

This project now implements **two complete self-improvement loops** operating at different levels:

- **Level 2 (`skills auto-optimize`)**: searches over skill text — the behavioral instructions attached to an agent. Safe, cheap, and immediately useful.
- **Level 3 (`agents auto-optimize`)**: searches over agent architecture — the system prompt, tool set, and step budget. This is the agent itself, not a hint attached to it.

Both loops share the same evaluation harness, the same convergence logic, and the same population-based search strategy. The difference is what gets generated, evaluated, and promoted.

The vision is a system where you specify a task, and the system hands you a better agent. Both levels are now built.

---

## The Capability Ladder

Self-improving agent systems exist on a spectrum. Each level changes *what* is being improved and *how autonomously*. This project implements Levels 1, 2, and 3. Level 4 is the explicit next frontier.

```
Level 0 — Static agents
          An agent is designed once and never updated.
          Failures accumulate; no systematic feedback loop.
          What changes: nothing.

Level 1 — Human-assisted refinement                  ← 'skills optimize'
          A human reads traces, identifies what went wrong, proposes one change.
          Each change is manually reviewed before being applied.
          What changes: skill text, one revision at a time.
          Signal: LLM judge rationale.

Level 2 — Autonomous skill optimization              ← 'skills auto-optimize' ✓ BUILT
          System generates a population of candidate skill revisions in parallel.
          Evaluates each against the benchmark. Promotes the best automatically.
          Iterates until convergence. Human reviews the final result, not each step.
          What changes: skill text (SKILL.md), autonomously over N iterations.
          Signal: empirical judge score across multiple tasks.

Level 3 — Agent architecture search                  ← 'agents auto-optimize' ✓ BUILT
          A meta-agent reads failure traces and proposes changes to the agent's
          own configuration: system prompt, tool selection, step budget.
          The agent being evaluated is different from the meta-agent doing the proposing.
          What changes: AgentConfig (system_prompt, tool_names, max_steps).
          Signal: empirical judge score across multiple tasks.
          No sandboxing required — configuration is declarative, not code.

Level 4 — Open-ended evolutionary improvement         ← next frontier
          A population of diverse full agent configurations evolves over time.
          Darwinian selection; agents spontaneously discover novel strategies.
          Darwin Gödel Machine: SWE-bench 20% → 50% fully autonomously.
          What changes: the entire agent stack including graph topology and code.
          Requires: full sandboxing, rollback, safety validation.
```

**Practical safety boundary:** Levels 0–3 are production-safe. Level 3 generates new system prompts and tool subsets — all plain text and list operations, no code execution. Level 4 involves generating and executing arbitrary Python and requires sandboxed subprocesses.

---

## Research Foundation

### The Core Papers

**ADAS — Automated Design of Agentic Systems (Shengran Hu et al., ICLR 2025)**
[arXiv:2408.08435](https://arxiv.org/abs/2408.08435)

The foundational paper for agent architecture search. A meta-agent iteratively programs novel agent configurations in code, storing them in a growing archive. Discovered agents outperformed hand-designed state-of-the-art across coding, science, and math benchmarks, with strong cross-domain transfer. The key insight: representing agents as code (Turing-complete) makes the search space theoretically unbounded.

This project's `agents auto-optimize` directly implements the ADAS pattern: a meta-agent proposes candidate `AgentConfig` objects, the evaluation harness scores them, and the best is promoted. The difference is that candidates are declarative (system prompt + tool list + step budget) rather than arbitrary Python — which makes the approach production-safe without sandboxing while still searching a meaningful configuration space.

---

**AFlow — Automated Agentic Workflow Generation (ICLR 2025)**
[arXiv:2410.10762](https://arxiv.org/abs/2410.10762)

Uses Monte Carlo Tree Search over code-represented agent workflows with reusable operators (Ensemble, Review & Revise). Achieves 5.7% average improvement over SOTA; smaller models match GPT-4o performance at 4.55% of inference cost by finding efficient workflow structures.

Motivates the `population_size` parameter at both levels: running N independent candidates and selecting the best by empirical score is a lightweight version of AFlow's ensemble exploration. Applied to skill text in Level 2; applied to agent configuration in Level 3.

---

**TextGrad — Automatic Differentiation via Text (Yuksekgonul et al., 2024)**
[arXiv:2406.07496](https://arxiv.org/abs/2406.07496)

Frames LLM critique as a "textual gradient": the judge's rationale about why an answer failed is the signal that drives revision, analogous to backpropagation in neural networks.

This is the mechanism behind both `propose_skill_revision()` (Level 2) and `propose_agent_config()` (Level 3). In both cases, the optimizer LLM receives the judge's rationale from failure traces — "missed unit normalization", "did not use calculator for intermediate steps" — and proposes targeted changes. The rationale is more actionable than a numeric score because it names the specific missing behavior.

---

**Gödel Agent (Xunjian Yin et al., ACL 2025)**
[arXiv:2410.04444](https://arxiv.org/abs/2410.04444)

The first self-referential LLM agent that dynamically modifies its own logic via prompting, guided by high-level objectives. Unlike ADAS, it searches the complete agent design space with no human-imposed constraints. Demonstrates +11% on MGSM mathematics over baseline.

Level 3 of this project is a constrained version of the Gödel Agent approach: the optimizer proposes changes to the agent's system prompt and tool set, but within a validated schema rather than arbitrary modification. The constraint makes it safe for production; the trade-off is a smaller search space. The convergence and population infrastructure built here would carry forward to a full Gödel-style implementation.

---

**Darwin Gödel Machine (Jenny Zhang et al., May 2025)**
[arXiv:2505.22954](https://arxiv.org/abs/2505.22954)

Maintains an archive of diverse coding agents, samples from it, generates improved variants using foundation models, and applies Darwinian evolutionary selection. Agents spontaneously developed novel code editing tools, context window management, and peer-review mechanisms. SWE-bench: 20.0% → 50.0% fully autonomously.

The most powerful existence proof that autonomous agent self-improvement is real and scalable. Establishes the upper bound for what this project evolves toward. Level 4 on the ladder above is a direct reference to this system.

---

**A Self-Improving Coding Agent (Robeyns et al., NeurIPS 2025)**
[arXiv:2504.15228](https://arxiv.org/abs/2504.15228)

Agent equipped with basic coding tools autonomously edits its own code. Data-efficient, non-gradient-based, driven by LLM reflection on failures. 17–53% performance gains on SWE Bench Verified.

Validates the core design choice in both Level 2 and Level 3 here: gradient-free, reflection-driven improvement is effective and does not require fine-tuning infrastructure. The judge rationale functions as a natural language "gradient" — imprecise but sufficient.

---

**Multiagent Finetuning (Vighnesh Subramaniam et al., ICLR 2025)**
[arXiv:2501.05707](https://arxiv.org/abs/2501.05707)

Multiple LLMs initialized from the same base, each independently specialized through interactions. Preserves diverse reasoning chains to avoid diminishing returns from single-model self-correction. Continues improving over far more rounds than single-agent approaches; resists collapse.

Directly motivates the `population_size > 1` design at both levels. `generate_population()` and `generate_agent_population()` each fire `population_size` independent LLM calls in parallel with the same prompt, creating diversity via sampling. The best by empirical evaluation is promoted — not the model's own preference.

---

**Agent0 — Self-Evolving Agents from Zero Data (Peng Xia et al., Nov 2025)**
[arXiv:2511.16043](https://arxiv.org/abs/2511.16043)

Dual-agent co-evolution: a Curriculum Agent (RL) generates progressively harder tasks; an Executor Agent (RL) learns to solve them. No human-curated data. Tool-integrated reasoning drives a virtuous capability spiral. Qwen3-8B-Base: +18% math reasoning, +24% general reasoning from zero.

Motivates the multi-task evaluation design: optimizing against a single fixed task risks overfitting. Both loops evaluate candidates against all provided `task_ids` and promote on average score. This is a lightweight version of the curriculum intuition — the current task set is fixed, but spanning multiple task types reduces single-task specialization.

---

**GVU Framework — Generator-Verifier-Updater (Dec 2025)**
[arXiv:2512.02731](https://arxiv.org/abs/2512.02731)

Formalizes the theoretical conditions for autonomous self-improvement. Defines the "ignition point" — the threshold at which a system can autonomously convert computation into capability gains without human input. The variance inequality condition ensures stable improvement.

Both loops in this project are concrete GVU instantiations:

| GVU Role | Level 2 (skills) | Level 3 (agent config) |
|----------|-----------------|------------------------|
| **Generator** | `generate_population()` — N parallel skill revisions | `generate_agent_population()` — N parallel AgentConfig proposals |
| **Verifier** | `judge_answer()` + `run_deterministic_checks()` | same — unchanged |
| **Updater** | `select_best()` + archive + write SKILL.md | `select_best_config()` + write final_config.json |

---

## How It Works

### System Architecture

Two optimization loops, one shared evaluation harness:

```
                    ┌─────────────────────────────────────────┐
                    │         Shared Evaluation Harness        │
                    │  BenchmarkAgent.run_task()               │
                    │  judge_answer()                          │
                    │  run_deterministic_checks()              │
                    │  BenchmarkTask + default_tasks.json      │
                    └──────────────┬──────────────────────────┘
                                   │
              ┌────────────────────┴────────────────────┐
              │                                         │
    ┌─────────▼──────────┐                   ┌──────────▼─────────┐
    │  Level 2            │                   │  Level 3            │
    │  skills auto-optimize│                   │  agents auto-optimize│
    │  loop.py            │                   │  agent_loop.py      │
    │                     │                   │                     │
    │  What changes:      │                   │  What changes:      │
    │  SKILL.md text      │                   │  AgentConfig        │
    │                     │                   │  (system_prompt,    │
    │  Meta-agent:        │                   │   tool_names,       │
    │  propose_skill_     │                   │   max_steps)        │
    │  revision()         │                   │                     │
    │                     │                   │  Meta-agent:        │
    │  Candidates:        │                   │  propose_agent_     │
    │  .md files          │                   │  config()           │
    │                     │                   │                     │
    └─────────────────────┘                   │  Candidates:        │
                                              │  .json files        │
                                              └─────────────────────┘
```

### The Shared Loop (both levels)

```
1. Run baseline (no config / no skill) across all tasks → baseline traces + scores
           ↓
2. Run current configuration across all tasks → initial score
           ↓
3. Identify primary task: worst-performing task (most optimization signal)
           ↓
4. [ITERATE until converged or max_iters]
   a. Re-evaluate current config on primary task → current trace
   b. Generate population_size candidates in parallel (meta-agent reads traces)
   c. Evaluate each candidate across ALL tasks → avg judge score
   d. Promote best candidate if strictly better than current score
   e. Append score to trajectory; check convergence
           ↓
5. Save final configuration + full result JSON
```

### Level 2 — Skill Text Search

The meta-agent in `propose_skill_revision()` receives:
- The task description
- The current SKILL.md content
- The no-skill trace (tool calls, final answer, judge rationale)
- The current-skill trace (same)

It returns a revised SKILL.md with a minimal, targeted change. Candidates are written to `.md` files. When promoted, the skill file is updated and previous versions are archived to `_history/`.

### Level 3 — Agent Configuration Search

The meta-agent in `propose_agent_config()` receives:
- The task description
- The current `AgentConfig` (system prompt, tool names, max steps)
- The baseline trace (no config)
- The current config trace

It returns JSON conforming to this schema:
```json
{
  "name": "string",
  "system_prompt": "string (under 300 words)",
  "tool_names": ["search_documents", "read_document", "list_documents", "calculator"],
  "max_steps": 8
}
```

The JSON is parsed into a new `AgentConfig`. Invalid tool names are filtered out. If parsing fails entirely, the fallback returns a copy of the current config (no regression). Candidates are written to `.json` files.

When a candidate config is evaluated, `BenchmarkAgent.run_task()` uses it directly — it replaces the default `BASE_SYSTEM_PROMPT`, filters the tool set, and overrides the step budget.

### Key Design Decisions Shared by Both Levels

**Population diversity over single candidate.** N independent LLM calls with the same prompt produce diversity via temperature sampling. The best by empirical score is promoted — not the model's own preference among its suggestions.

**Worst-task as optimization signal.** The primary task for candidate generation is always the worst-performing task. This focuses the meta-agent's attention where the gap is largest.

**Multi-task evaluation.** Each candidate is scored as the average across all provided tasks. Promotion requires being strictly better on average, not just on the primary task.

**Judge rationale as gradient.** The meta-agent receives the judge's rationale, not just the score. The rationale names the specific failing behavior, which is the minimal information needed to propose a targeted fix.

**Convergence by score or plateau.** The loop stops when `avg_score >= threshold` (success) or when the last `patience` iterations each improved by less than `min_delta` (diminishing returns).

**Human-in-the-loop by default.** `--auto-apply` must be set explicitly. Default behavior saves candidates to disk without modifying the live skill file or config.

### Convergence Logic (shared)

```python
# threshold_met: achieved target quality
if score_trajectory[-1] >= score_threshold:
    return True, "threshold_met"

# no_improvement: last `patience` iterations each improved by < min_delta
if len(score_trajectory) > patience:
    recent_deltas = [trajectory[i] - trajectory[i-1] for i in range(-patience, 0)]
    if all(delta < min_delta for delta in recent_deltas):
        return True, "no_improvement"
```

### Output Structure

**Level 2 (skills):**
```
artifacts/runs/auto-optimize-{skill}-{timestamp}/
├── candidates/
│   ├── iter01_candidate00.md   ← proposed skill revision
│   ├── iter01_candidate01.md
│   └── ...
├── score_trajectory.json
├── optimization_result.json
└── optimization_report.md
```

**Level 3 (agents):**
```
artifacts/runs/agent-optimize-{config-name}-{timestamp}/
├── candidates/
│   ├── iter01_candidate00.json   ← proposed AgentConfig
│   ├── iter01_candidate01.json
│   └── ...
├── score_trajectory.json
├── current_config.json           ← updated on each promotion (if --auto-apply)
├── final_config.json             ← always written at end of run
└── agent_optimization_result.json
```

---

## Relationship to the Broader Lab

Both optimization systems are **consumers** of the lab's existing infrastructure:

| Component | Level 2 (skills) | Level 3 (agents) |
|-----------|-----------------|-----------------|
| `BenchmarkAgent.run_task()` | Yes — `override_skills` param | Yes — `agent_config` param |
| `judge_answer()` | Yes — unchanged | Yes — unchanged |
| `run_deterministic_checks()` | Yes — via judge_answer | Yes — via judge_answer |
| Task benchmark (`default_tasks.json`) | Yes — same 9 tasks | Yes — same 9 tasks |
| Trace format (JSON schema) | Yes — same format | Yes — same format |
| `check_convergence()` | Yes | Yes |
| `select_best()` / `select_best_config()` | `select_best()` | `select_best_config()` |
| Meta-agent | `propose_skill_revision()` | `propose_agent_config()` |
| Population generator | `generate_population()` | `generate_agent_population()` |

The three benchmark regimes (no-skill, full-library, retrieved-skill) are unchanged. Running `benchmark run` after either optimization loop shows whether improvements hold in the full comparison.

---

## What This Is Not

- **Not model fine-tuning.** No weights are updated at either level. Only text (skill content or system prompt) and configuration (tool list, step budget) change.
- **Not graph topology modification.** The LangGraph graph structure in `agent.py` — the nodes, edges, and routing logic — is not modified. That is Level 4 territory.
- **Not RLHF/RLAIF.** No reward model is trained. The judge is a frozen LLM call used as a proxy reward signal.
- **Not fully autonomous by default.** The `--auto-apply` flag must be set explicitly at both levels.

---

## Open Problems and Future Directions

1. **Evaluation overfitting.** Configurations optimized against the same 9 tasks may overfit. Holding out a separate test set and measuring out-of-distribution generalization is the natural next step.

2. **Cross-level interaction.** Level 2 and Level 3 are currently run independently. A configuration that works well for the default skill set may not work as well for optimized skills, and vice versa. Joint optimization is an open problem.

3. **Level 4: graph topology search.** Allowing the optimizer to propose changes to `agent.py` itself (graph nodes, routing logic, new tool implementations) is the next capability tier. The evaluation harness is already ready; the remaining work is sandboxed subprocess execution per candidate.

4. **Curriculum task generation.** Agent0-style: generate new, harder tasks when the agent masters the current benchmark. This would break the fixed-benchmark ceiling and enable open-ended improvement.

5. **DSPy / TextGrad integration.** Replacing `propose_skill_revision()` or `propose_agent_config()` with a TextGrad `Variable` or DSPy `MIPROv2` optimizer would allow direct comparison against principled gradient-based baselines.

6. **Population archive.** Currently only the best candidate per iteration is promoted. Maintaining an archive of all previously evaluated configurations (ADAS-style) and sampling from it to seed future iterations would reduce re-exploration of already-visited regions.
