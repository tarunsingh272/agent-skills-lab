"""Level 3 autonomous agent optimization loop.

Searches over AgentConfig (system prompt, tool set, step budget) rather than skill text.
The meta-agent reads failure traces, proposes a population of candidate configurations,
evaluates each on the benchmark, promotes the best, and iterates until convergence.

This is structurally identical to loop.py (Level 2) but operates on a different unit:
  Level 2: skill text  →  SKILL.md files
  Level 3: agent config →  AgentConfig dataclass (saved as JSON)
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable

from agent_skills_lab.agent import BenchmarkAgent
from agent_skills_lab.config import PROJECT_ROOT, Settings
from agent_skills_lab.evaluation import judge_answer
from agent_skills_lab.optimizer import generate_agent_population
from agent_skills_lab.schemas import (
    AgentConfig,
    AgentConfigResult,
    AgentOptimizationRun,
    AgentRunResult,
    BenchmarkTask,
)
from agent_skills_lab.self_improve.convergence import check_convergence
from agent_skills_lab.self_improve.population import select_best_config


def _run_and_judge(
    agent: BenchmarkAgent,
    task: BenchmarkTask,
    config: AgentConfig | None,
    settings: Settings,
) -> AgentRunResult:
    """Run the agent on a task with the given config and judge the result.

    Uses regime='no-skill' because agent_config provides all behavioral guidance
    directly via system_prompt. Injecting skills on top would create double-guidance.
    """
    run = agent.run_task(task, regime="no-skill", agent_config=config)
    run.judge = judge_answer(
        task, run.final_answer, run.tool_events, settings,
        selected_skills=run.selected_skills,
    )
    return run


def _avg_score(runs: dict[str, AgentRunResult]) -> float:
    scores = [r.judge.overall_score for r in runs.values() if r.judge]
    return sum(scores) / len(scores) if scores else 0.0


def run_agent_optimize(
    tasks: list[BenchmarkTask],
    settings: Settings,
    initial_config: AgentConfig | None = None,
    max_iters: int = 5,
    score_threshold: float = 0.85,
    population_size: int = 3,
    auto_apply: bool = False,
    output_dir: Path | None = None,
    dry_run: bool = False,
    on_iteration_complete: Callable[[int, float, list[AgentConfigResult]], None] | None = None,
) -> AgentOptimizationRun:
    """Run the Level 3 autonomous agent optimization loop.

    Each iteration:
    1. Re-evaluates the current AgentConfig on the worst-performing task.
    2. Generates population_size candidate configs in parallel via a meta-agent.
    3. Evaluates each candidate across all tasks (avg judge score).
    4. Promotes the best candidate if it strictly improves the current score.
    5. Checks convergence (threshold met or no improvement over patience iters).

    Args:
        tasks: One or more BenchmarkTask instances to evaluate against.
        settings: Lab settings (model names, pricing, etc.).
        initial_config: Starting AgentConfig. Defaults to AgentConfig.default().
        max_iters: Maximum number of optimization iterations.
        score_threshold: Average judge score at which to stop early.
        population_size: Number of independent candidate configs per iteration.
        auto_apply: Persist the best config to output_dir/current_config.json on each promotion.
        output_dir: Where to write candidate JSONs, trajectory, and result.
        dry_run: Run only one iteration; never write to disk.
        on_iteration_complete: Optional callback(iteration, best_score, candidates).

    Returns:
        AgentOptimizationRun with full trajectory, candidate list, and final AgentConfig.
    """
    agent = BenchmarkAgent(settings)
    config = initial_config or AgentConfig.default(max_steps=settings.max_agent_steps)

    if output_dir is None:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        output_dir = PROJECT_ROOT / "artifacts" / "runs" / f"agent-optimize-{config.name}-{ts}"
    output_dir.mkdir(parents=True, exist_ok=True)
    candidates_dir = output_dir / "candidates"
    candidates_dir.mkdir(exist_ok=True)

    # --- Baseline: run without any config (pure default agent) ---
    baseline_runs: dict[str, AgentRunResult] = {
        task.id: _run_and_judge(agent, task, None, settings) for task in tasks
    }

    # --- Initial config evaluation ---
    initial_runs: dict[str, AgentRunResult] = {
        task.id: _run_and_judge(agent, task, config, settings) for task in tasks
    }
    initial_score = _avg_score(initial_runs)
    current_config = config
    current_score = initial_score
    score_trajectory: list[float] = [initial_score]
    all_candidates: list[AgentConfigResult] = []

    # Primary task = worst-performing task (most room for improvement)
    primary_task = min(
        tasks,
        key=lambda t: (
            initial_runs[t.id].judge.overall_score if initial_runs[t.id].judge else 0.0
        ),
    )

    converged = False
    convergence_reason = "max_iters"

    for iteration in range(1, max_iters + 1):
        # Re-evaluate current config on primary task (tracks changes after promotions)
        current_run = _run_and_judge(agent, primary_task, current_config, settings)

        # Generate a population of candidate configs in parallel
        raw_candidates = generate_agent_population(
            task=primary_task,
            current_config=current_config,
            baseline_run=baseline_runs[primary_task.id],
            current_run=current_run,
            population_size=population_size,
            settings=settings,
        )

        # Evaluate each candidate across all tasks
        iter_candidates: list[AgentConfigResult] = []
        for i, (cand_config, _metrics) in enumerate(raw_candidates):
            # Save candidate config to disk for inspection
            cand_path = candidates_dir / f"iter{iteration:02d}_candidate{i:02d}.json"
            cand_path.write_text(
                json.dumps(cand_config.to_dict(), indent=2), encoding="utf-8"
            )

            # Skip candidates with no valid tools (validation already happened in propose_agent_config,
            # but a paranoid check here prevents crashing the evaluation loop)
            if not cand_config.validated_tool_names():
                iter_candidates.append(
                    AgentConfigResult(
                        iteration=iteration,
                        candidate_index=i,
                        agent_config=cand_config,
                        judge_score=0.0,
                        passed=False,
                        judge_rationale="No valid tool names — skipped",
                        was_promoted=False,
                    )
                )
                continue

            cand_runs = {
                task.id: _run_and_judge(agent, task, cand_config, settings)
                for task in tasks
            }
            cand_score = _avg_score(cand_runs)
            cand_passed = all(r.passed for r in cand_runs.values())
            cand_rationale = "; ".join(
                (r.judge.rationale[:80] if r.judge else "n/a") for r in cand_runs.values()
            )

            iter_candidates.append(
                AgentConfigResult(
                    iteration=iteration,
                    candidate_index=i,
                    agent_config=cand_config,
                    judge_score=cand_score,
                    passed=cand_passed,
                    judge_rationale=cand_rationale,
                    was_promoted=False,
                )
            )

        all_candidates.extend(iter_candidates)

        # Promote the best candidate if it improves current score
        best = select_best_config(iter_candidates, current_score)
        if best is not None:
            best.was_promoted = True
            current_config = best.agent_config
            current_score = best.judge_score
            if not dry_run and auto_apply:
                (output_dir / "current_config.json").write_text(
                    json.dumps(current_config.to_dict(), indent=2), encoding="utf-8"
                )

        score_trajectory.append(current_score)

        # Persist trajectory after every iteration
        (output_dir / "score_trajectory.json").write_text(
            json.dumps(score_trajectory, indent=2), encoding="utf-8"
        )

        if on_iteration_complete is not None:
            on_iteration_complete(iteration, current_score, iter_candidates)

        # Check convergence
        converged, convergence_reason = check_convergence(score_trajectory, score_threshold)
        if converged or dry_run:
            break

    # Always save the final config
    (output_dir / "final_config.json").write_text(
        json.dumps(current_config.to_dict(), indent=2), encoding="utf-8"
    )

    result = AgentOptimizationRun(
        task_ids=[t.id for t in tasks],
        initial_config_name=config.name,
        max_iters=max_iters,
        score_threshold=score_threshold,
        population_size=population_size,
        auto_apply=auto_apply,
        iterations_run=len(score_trajectory) - 1,
        converged=converged,
        convergence_reason=convergence_reason,
        initial_score=initial_score,
        final_score=current_score,
        score_trajectory=score_trajectory,
        candidates=all_candidates,
        final_config=current_config,
    )

    (output_dir / "agent_optimization_result.json").write_text(
        json.dumps(result.to_dict(), indent=2), encoding="utf-8"
    )
    return result
