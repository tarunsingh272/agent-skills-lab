from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from agent_skills_lab.agent import BenchmarkAgent
from agent_skills_lab.config import PROJECT_ROOT, Settings
from agent_skills_lab.evaluation import judge_answer
from agent_skills_lab.optimizer import generate_population
from agent_skills_lab.schemas import AgentRunResult, BenchmarkTask, CandidateResult, OptimizationRun
from agent_skills_lab.skills import parse_skill
from agent_skills_lab.self_improve.convergence import check_convergence
from agent_skills_lab.self_improve.population import select_best


def _run_and_judge(
    agent: BenchmarkAgent,
    task: BenchmarkTask,
    regime: str,
    settings: Settings,
    override_skills=None,
) -> AgentRunResult:
    run = agent.run_task(task, regime=regime, override_skills=override_skills)
    run.judge = judge_answer(
        task, run.final_answer, run.tool_events, settings, selected_skills=run.selected_skills
    )
    return run


def _avg_score(runs: dict[str, AgentRunResult]) -> float:
    scores = [r.judge.overall_score for r in runs.values() if r.judge]
    return sum(scores) / len(scores) if scores else 0.0


def _archive_skill(skill_path: Path, label: str) -> Path:
    history_dir = skill_path.parent / "_history"
    history_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive_path = history_dir / f"SKILL-{label}-{ts}.md"
    archive_path.write_text(skill_path.read_text(encoding="utf-8"), encoding="utf-8")
    return archive_path


def run_autonomous_optimize(
    skill_path: Path,
    tasks: list[BenchmarkTask],
    settings: Settings,
    max_iters: int = 5,
    score_threshold: float = 0.85,
    population_size: int = 3,
    auto_apply: bool = False,
    output_dir: Path | None = None,
    dry_run: bool = False,
    on_iteration_complete: "callable[[int, float, list[CandidateResult]], None] | None" = None,
) -> OptimizationRun:
    """Run the autonomous optimization loop for a single skill against one or more tasks.

    Each iteration:
    1. Evaluates the current skill on all tasks to get a score.
    2. Generates `population_size` candidate revisions in parallel using the
       worst-performing task's traces as the optimization signal.
    3. Evaluates each candidate across all tasks.
    4. Promotes the best candidate if it strictly improves the current score.
    5. Checks convergence (threshold met or no improvement over `patience` iters).

    Args:
        skill_path: Path to the SKILL.md file to optimize.
        tasks: One or more BenchmarkTask instances to evaluate against.
        settings: Lab settings (model names, pricing, etc.).
        max_iters: Maximum number of optimization iterations.
        score_threshold: Average judge score at which to stop early.
        population_size: Number of independent candidate revisions per iteration.
        auto_apply: Write promoted candidates to skill_path automatically.
        output_dir: Where to write traces, candidates, and result JSON.
        dry_run: Run only one iteration; never write to skill_path.
        on_iteration_complete: Optional callback(iteration, best_score, candidates).

    Returns:
        OptimizationRun with full score trajectory, candidate list, and final skill text.
    """
    agent = BenchmarkAgent(settings)
    skill = parse_skill(skill_path)
    skill_name = skill.name

    if output_dir is None:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        output_dir = PROJECT_ROOT / "artifacts" / "runs" / f"auto-optimize-{skill_name}-{ts}"
    output_dir.mkdir(parents=True, exist_ok=True)
    candidates_dir = output_dir / "candidates"
    candidates_dir.mkdir(exist_ok=True)

    # --- Baseline (no-skill) runs for all tasks ---
    baseline_runs: dict[str, AgentRunResult] = {
        task.id: _run_and_judge(agent, task, "no-skill", settings) for task in tasks
    }

    # --- Initial skilled runs ---
    current_skill_text = skill_path.read_text(encoding="utf-8")
    initial_skilled_runs: dict[str, AgentRunResult] = {
        task.id: _run_and_judge(
            agent, task, "retrieved-skill", settings, override_skills=[skill]
        )
        for task in tasks
    }
    initial_score = _avg_score(initial_skilled_runs)
    current_score = initial_score
    score_trajectory: list[float] = [initial_score]
    all_candidates: list[CandidateResult] = []

    # Primary task = worst-performing task (most room for improvement)
    primary_task = min(
        tasks,
        key=lambda t: (
            initial_skilled_runs[t.id].judge.overall_score
            if initial_skilled_runs[t.id].judge
            else 0.0
        ),
    )

    converged = False
    convergence_reason = "max_iters"

    for iteration in range(1, max_iters + 1):
        # Write current skill text to a temp path for revision generation
        temp_skill_path = candidates_dir / f"_current_iter{iteration:02d}.md"
        temp_skill_path.write_text(current_skill_text, encoding="utf-8")
        current_skill_obj = parse_skill(temp_skill_path)

        # Re-evaluate current skill on primary task (tracks improvement after promotions)
        current_skilled_run = _run_and_judge(
            agent, primary_task, "retrieved-skill", settings, override_skills=[current_skill_obj]
        )

        # Generate a population of candidate revisions in parallel
        raw_candidates = generate_population(
            task=primary_task,
            skill_path=temp_skill_path,
            baseline_run=baseline_runs[primary_task.id],
            skilled_run=current_skilled_run,
            population_size=population_size,
            settings=settings,
        )
        temp_skill_path.unlink(missing_ok=True)

        # Evaluate each candidate across all tasks
        iter_candidates: list[CandidateResult] = []
        for i, (candidate_text, _metrics) in enumerate(raw_candidates):
            cand_path = candidates_dir / f"iter{iteration:02d}_candidate{i:02d}.md"
            cand_path.write_text(candidate_text + "\n", encoding="utf-8")

            try:
                cand_skill = parse_skill(cand_path)
            except ValueError:
                iter_candidates.append(
                    CandidateResult(
                        iteration=iteration,
                        candidate_index=i,
                        skill_text=candidate_text,
                        judge_score=0.0,
                        passed=False,
                        judge_rationale="Invalid skill frontmatter — skipped",
                        was_promoted=False,
                    )
                )
                continue

            cand_runs = {
                task.id: _run_and_judge(
                    agent, task, "retrieved-skill", settings, override_skills=[cand_skill]
                )
                for task in tasks
            }
            cand_score = _avg_score(cand_runs)
            cand_passed = all(r.passed for r in cand_runs.values())
            cand_rationale = "; ".join(
                (r.judge.rationale[:80] if r.judge else "n/a") for r in cand_runs.values()
            )

            iter_candidates.append(
                CandidateResult(
                    iteration=iteration,
                    candidate_index=i,
                    skill_text=candidate_text,
                    judge_score=cand_score,
                    passed=cand_passed,
                    judge_rationale=cand_rationale,
                    was_promoted=False,
                )
            )

        all_candidates.extend(iter_candidates)

        # Promote the best candidate if it improves current score
        best = select_best(iter_candidates, current_score)
        if best is not None:
            best.was_promoted = True
            current_score = best.judge_score
            current_skill_text = best.skill_text
            if not dry_run and auto_apply:
                _archive_skill(skill_path, f"iter{iteration:02d}")
                skill_path.write_text(current_skill_text + "\n", encoding="utf-8")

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

    # Final apply: if auto_apply but the skill on disk differs (e.g. first iteration wrote nothing)
    if not dry_run and auto_apply:
        on_disk = skill_path.read_text(encoding="utf-8").strip()
        if current_skill_text.strip() != on_disk:
            _archive_skill(skill_path, "final")
            skill_path.write_text(current_skill_text + "\n", encoding="utf-8")

    result = OptimizationRun(
        skill_name=skill_name,
        skill_path=str(skill_path),
        task_ids=[t.id for t in tasks],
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
        final_skill_text=current_skill_text,
    )

    (output_dir / "optimization_result.json").write_text(
        json.dumps(result.to_dict(), indent=2), encoding="utf-8"
    )
    return result
