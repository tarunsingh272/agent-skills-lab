from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from agent_skills_lab.agent import BenchmarkAgent
from agent_skills_lab.config import PROJECT_ROOT, get_settings
from agent_skills_lab.evaluation import judge_answer
from agent_skills_lab.metrics import ablation_delta, aggregate_runs, render_markdown_summary, render_optimization_report
from agent_skills_lab.optimizer import draft_skill, propose_skill_revision
from agent_skills_lab.schemas import AgentConfig, AgentRunResult
from agent_skills_lab.skills import lint_skill, parse_skill
from agent_skills_lab.tasks import get_task_by_id, load_tasks

console = Console()
app = typer.Typer(help="Benchmark Claude-style agent skills with real LLM calls.")
benchmark_app = typer.Typer(help="Run and summarize benchmarks.")
skills_app = typer.Typer(help="Draft, lint, and optimize skills.")
agents_app = typer.Typer(help="Optimize agent architecture (system prompt, tools, step budget).")
app.add_typer(benchmark_app, name="benchmark")
app.add_typer(skills_app, name="skills")
app.add_typer(agents_app, name="agents")


def _archive_skill(skill_path: Path, skill_dir: Path, label: str = "") -> Path:
    """Copy the current SKILL.md to its own _history/ subfolder with a timestamp."""
    history_dir = skill_path.parent / "_history"
    history_dir.mkdir(parents=True, exist_ok=True)
    suffix = f"-{label}" if label else ""
    skill_name = skill_path.parent.name
    archive_path = history_dir / f"SKILL{suffix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    archive_path.write_text(skill_path.read_text(encoding="utf-8"), encoding="utf-8")
    return archive_path


def _default_output_dir() -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return PROJECT_ROOT / "artifacts" / "runs" / f"run-{timestamp}"


def _write_trace(output_dir: Path, run: AgentRunResult) -> None:
    trace_dir = output_dir / "traces"
    trace_dir.mkdir(parents=True, exist_ok=True)
    trace_path = trace_dir / f"{run.task_id}__{run.regime}.json"
    trace_path.write_text(json.dumps(run.to_dict(), indent=2), encoding="utf-8")


def _print_summary_table(summary: dict[str, dict[str, float]]) -> None:
    table = Table(title="Benchmark Summary")
    table.add_column("Regime")
    table.add_column("Success")
    table.add_column("Judge")
    table.add_column("Input Tokens")
    table.add_column("Cost USD")
    table.add_column("Latency s")
    table.add_column("Tool Calls")
    for regime, metrics in summary.items():
        table.add_row(
            regime,
            f"{metrics['success_rate']:.2f}",
            f"{metrics['avg_judge_score']:.2f}",
            f"{metrics['avg_input_tokens']:.0f}",
            f"{metrics['avg_total_cost_usd']:.5f}",
            f"{metrics['median_latency_seconds']:.2f}",
            f"{metrics['avg_tool_calls']:.2f}",
        )
    console.print(table)


@benchmark_app.command("run")
def benchmark_run(
    task_suite: Path = typer.Option(None, help="Path to the task suite JSON."),
    regimes: str = typer.Option("no-skill,full-library,retrieved-skill", help="Comma-separated regimes."),
    output_dir: Path = typer.Option(None, help="Directory for artifacts."),
    top_k_skills: int = typer.Option(None, help="Override top-k retrieved skills."),
    task_ids: str = typer.Option("", help="Optional comma-separated subset of task ids."),
    ablate_skills: bool = typer.Option(False, "--ablate-skills", help="Run leave-one-skill-out ablation on full-library regime."),
) -> None:
    settings = get_settings()
    task_suite = task_suite or settings.task_suite_path
    output_dir = output_dir or _default_output_dir()
    output_dir.mkdir(parents=True, exist_ok=True)

    tasks = load_tasks(task_suite)
    requested_task_ids = {item.strip() for item in task_ids.split(",") if item.strip()}
    if requested_task_ids:
        tasks = [task for task in tasks if task.id in requested_task_ids]
        if not tasks:
            raise typer.BadParameter("No tasks matched --task-ids.")
    requested_regimes = [item.strip() for item in regimes.split(",") if item.strip()]
    agent = BenchmarkAgent(settings)
    runs: list[AgentRunResult] = []

    for task in tasks:
        for regime in requested_regimes:
            console.print(f"Running [bold]{task.id}[/bold] under [cyan]{regime}[/cyan]...")
            run = agent.run_task(task, regime=regime, top_k=top_k_skills)
            run.judge = judge_answer(task, run.final_answer, run.tool_events, settings, selected_skills=run.selected_skills)
            runs.append(run)
            _write_trace(output_dir, run)

    # Leave-one-skill-out ablation
    ablation_runs: list[AgentRunResult] = []
    if ablate_skills:
        console.print("\n[bold]Running skill ablation (leave-one-skill-out)...[/bold]")
        for dropped_skill in agent.skills:
            reduced = [s for s in agent.skills if s.name != dropped_skill.name]
            ablation_regime = f"ablate-{dropped_skill.name}"
            for task in tasks:
                console.print(f"  Ablating [yellow]{dropped_skill.name}[/yellow] on [bold]{task.id}[/bold]...")
                run = agent.run_task(task, regime=ablation_regime, override_skills=reduced)
                run.judge = judge_answer(task, run.final_answer, run.tool_events, settings, selected_skills=run.selected_skills)
                ablation_runs.append(run)
                _write_trace(output_dir, run)

    all_runs = runs + ablation_runs
    results_path = output_dir / "results.json"
    results_path.write_text(
        json.dumps([run.to_dict() for run in all_runs], indent=2),
        encoding="utf-8",
    )

    summary = aggregate_runs(all_runs)
    summary_text = render_markdown_summary(summary)
    (output_dir / "summary.md").write_text(summary_text, encoding="utf-8")
    latest_dir = PROJECT_ROOT / "artifacts" / "runs" / "latest"
    latest_dir.mkdir(parents=True, exist_ok=True)
    (latest_dir / "results.json").write_text(results_path.read_text(encoding="utf-8"), encoding="utf-8")
    (latest_dir / "summary.md").write_text(summary_text, encoding="utf-8")
    _print_summary_table(summary)

    if ablation_runs:
        deltas = ablation_delta(summary)
        if deltas:
            ablation_table = Table(title="Skill Ablation (vs full-library)")
            ablation_table.add_column("Dropped Skill")
            ablation_table.add_column("Success Δ")
            ablation_table.add_column("Judge Δ")
            for row in deltas:
                ablation_table.add_row(
                    str(row["dropped_skill"]),
                    f"{row['success_rate_delta']:+.2f}",
                    f"{row['judge_score_delta']:+.2f}",
                )
            console.print(ablation_table)

    console.print(f"Artifacts written to [bold]{output_dir}[/bold]")


@benchmark_app.command("summarize")
def benchmark_summarize(
    results: Path = typer.Option(..., exists=True, help="Path to benchmark results.json."),
) -> None:
    payload = json.loads(results.read_text(encoding="utf-8"))
    by_regime: dict[str, list[dict[str, object]]] = {}
    for item in payload:
        by_regime.setdefault(item["regime"], []).append(item)

    table = Table(title="Benchmark Summary")
    table.add_column("Regime")
    table.add_column("Success")
    table.add_column("Judge")
    table.add_column("Input Tokens")
    table.add_column("Cost USD")
    table.add_column("Latency s")
    for regime, items in by_regime.items():
        count = len(items)
        success = sum(1 for item in items if item["passed"]) / count
        judge = sum(item["judge"]["accuracy"] * 0.6 + item["judge"]["completeness"] * 0.25 + item["judge"]["tool_use"] * 0.15 for item in items) / count
        input_tokens = sum(item["input_tokens"] for item in items) / count
        cost = sum(item["total_cost_usd"] + item["judge"]["cost_usd"] for item in items) / count
        latency = sum(item["latency_seconds"] for item in items) / count
        table.add_row(regime, f"{success:.2f}", f"{judge:.2f}", f"{input_tokens:.0f}", f"{cost:.5f}", f"{latency:.2f}")
    console.print(table)


@skills_app.command("lint")
def skills_lint(
    path: Path = typer.Argument(..., exists=True, help="Skill file or directory to lint."),
) -> None:
    targets = sorted(path.glob("*/SKILL.md")) if path.is_dir() else [path]
    table = Table(title="Skill Lint")
    table.add_column("Skill")
    table.add_column("Words")
    table.add_column("Issues")
    for skill_path in targets:
        report = lint_skill(skill_path)
        table.add_row(report["name"], str(report["word_count"]), "\n".join(report["issues"]) or "clean")
    console.print(table)


@skills_app.command("draft")
def skills_draft(
    name: str = typer.Option(..., help="Skill name in lowercase-hyphen format."),
    description: str = typer.Option(..., help="When the skill should be used."),
    brief: str = typer.Option(..., help="Short description of the behavior to encode."),
    output: Path = typer.Option(None, help="Where to write the skill."),
) -> None:
    settings = get_settings()
    output = output or (settings.skill_dir / name / "SKILL.md")
    output.parent.mkdir(parents=True, exist_ok=True)
    markdown, metrics = draft_skill(name, description, brief, settings)
    if output.exists():
        archive = _archive_skill(output, settings.skill_dir, label="pre-draft")
        console.print(f"Archived previous version to {archive}")
    output.write_text(markdown + "\n", encoding="utf-8")
    console.print(f"Wrote {output}")
    console.print(f"Optimizer cost: ${metrics['cost_usd']:.5f}, tokens: {metrics['total_tokens']}")


@skills_app.command("optimize")
def skills_optimize(
    skill_path: Path = typer.Option(..., exists=True, help="Existing skill to optimize."),
    task_id: str = typer.Option(..., help="Task id from the benchmark suite."),
    task_suite: Path = typer.Option(None, help="Path to the task suite JSON."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show comparison table and save candidate without applying. Human decides next step."),
    iterations: int = typer.Option(1, min=1, max=10, help="Auto-apply N iterations without human review. Use --dry-run instead for human-in-the-loop."),
) -> None:
    settings = get_settings()
    task_suite = task_suite or settings.task_suite_path
    task = get_task_by_id(task_suite, task_id)
    agent = BenchmarkAgent(settings)
    candidate_dir = settings.artifacts_root / "skill_candidates"
    candidate_dir.mkdir(parents=True, exist_ok=True)

    # Create a timestamped output directory for this entire optimization run
    skill_name = parse_skill(skill_path).name
    run_timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    output_dir = settings.artifacts_root / "runs" / f"optimize-{skill_name}-{run_timestamp}"
    output_dir.mkdir(parents=True, exist_ok=True)
    all_runs: list[AgentRunResult] = []

    for iteration in range(1, iterations + 1):
        if iterations > 1:
            console.print(f"\n[bold]Iteration {iteration}/{iterations}[/bold]")

        iter_label = f"iter{iteration:02d}" if iterations > 1 else "iter01"
        skill = parse_skill(skill_path)

        console.print("Running no-skill baseline...")
        baseline = agent.run_task(task, regime="no-skill")
        baseline.judge = judge_answer(task, baseline.final_answer, baseline.tool_events, settings, selected_skills=baseline.selected_skills)
        baseline.regime = f"no-skill-{iter_label}"
        _write_trace(output_dir, baseline)
        all_runs.append(baseline)

        console.print("Running single-skill comparison...")
        skilled = agent.run_task(task, regime="retrieved-skill", override_skills=[skill])
        skilled.judge = judge_answer(task, skilled.final_answer, skilled.tool_events, settings, selected_skills=skilled.selected_skills)
        skilled.regime = f"current-skill-{iter_label}"
        _write_trace(output_dir, skilled)
        all_runs.append(skilled)

        revised_markdown, metrics = propose_skill_revision(task, skill_path, baseline, skilled, settings)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate_path = candidate_dir / f"{skill.name}-{iter_label}-{timestamp}.md"
        candidate_path.write_text(revised_markdown + "\n", encoding="utf-8")
        console.print(f"Optimizer cost: ${metrics['cost_usd']:.5f}, tokens: {metrics['total_tokens']}")

        # --- Closed feedback loop: verify the revision before asking for approval ---
        console.print("Verifying revised skill against task...")
        revised_skill = parse_skill(candidate_path)
        revised_run = agent.run_task(task, regime="retrieved-skill", override_skills=[revised_skill])
        revised_run.judge = judge_answer(task, revised_run.final_answer, revised_run.tool_events, settings, selected_skills=revised_run.selected_skills)
        revised_run.regime = f"revised-skill-{iter_label}"
        _write_trace(output_dir, revised_run)
        all_runs.append(revised_run)

        def _fmt_score(run: AgentRunResult) -> str:
            return f"{run.judge.overall_score:.2f}" if run.judge else "n/a"

        def _fmt_passed(run: AgentRunResult) -> str:
            return "[green]✓ pass[/green]" if run.passed else "[red]✗ fail[/red]"

        def _fmt_rationale(run: AgentRunResult) -> str:
            if not run.judge:
                return "n/a"
            r = run.judge.rationale
            return r[:70] + "..." if len(r) > 70 else r

        cmp = Table(title="Skill Revision Evaluation", show_lines=True)
        cmp.add_column("Run", style="bold")
        cmp.add_column("Score", justify="right")
        cmp.add_column("Passed")
        cmp.add_column("Tool Calls", justify="right")
        cmp.add_column("Judge Rationale")
        cmp.add_row(
            "no-skill (baseline)",
            _fmt_score(baseline), _fmt_passed(baseline),
            str(baseline.tool_calls), _fmt_rationale(baseline),
        )
        cmp.add_row(
            f"current skill ({skill.name})",
            _fmt_score(skilled), _fmt_passed(skilled),
            str(skilled.tool_calls), _fmt_rationale(skilled),
        )
        cmp.add_row(
            "revised skill (candidate)",
            _fmt_score(revised_run), _fmt_passed(revised_run),
            str(revised_run.tool_calls), _fmt_rationale(revised_run),
        )
        console.print(cmp)

        current_score = skilled.judge.overall_score if skilled.judge else 0.0
        revised_score = revised_run.judge.overall_score if revised_run.judge else 0.0
        delta = revised_score - current_score
        delta_color = "green" if delta >= 0 else "red"
        console.print(f"Score delta (revised vs current): [{delta_color}]{delta:+.2f}[/{delta_color}]")
        console.print(f"\nCandidate saved to [bold]{candidate_path}[/bold]")
        # -------------------------------------------------------------------------

        # Write accumulated results after every iteration so they are always up to date
        results_path = output_dir / "results.json"
        results_path.write_text(
            json.dumps([run.to_dict() for run in all_runs], indent=2), encoding="utf-8"
        )
        summary = aggregate_runs(all_runs)
        summary_text = render_markdown_summary(summary)
        (output_dir / "summary.md").write_text(summary_text, encoding="utf-8")
        console.print(f"Traces + results written to [dim]{output_dir}[/dim]")

        if dry_run:
            console.print("\n[bold yellow]── Human-in-the-loop: your turn ──[/bold yellow]")
            console.print(f"  [green]► Apply + next iteration:[/green]")
            console.print(f"      skilllab skills apply --candidate-path {candidate_path} --skill-path {skill_path}")
            console.print(f"      skilllab skills optimize --skill-path {skill_path} --task-id {task_id} --dry-run")
            console.print(f"  [green]► Apply and stop:[/green]")
            console.print(f"      skilllab skills apply --candidate-path {candidate_path} --skill-path {skill_path}")
            console.print(f"  [red]► Discard:[/red]")
            console.print(f"      rm {candidate_path}")
            console.print("\n[dim]Tip: stop iterating when delta < +0.02 or turns negative.[/dim]")
            break

        archive = _archive_skill(skill_path, settings.skill_dir, label=iter_label)
        console.print(f"Archived previous version to {archive}")
        skill_path.write_text(revised_markdown + "\n", encoding="utf-8")
        console.print(f"[green]Updated {skill_path}[/green]")


@skills_app.command("auto-optimize")
def skills_auto_optimize(
    skill_path: Path = typer.Option(..., exists=True, help="Existing SKILL.md to optimize."),
    task_ids: str = typer.Option(..., help="Comma-separated task ids to optimize against."),
    task_suite: Path = typer.Option(None, help="Path to the task suite JSON."),
    max_iters: int = typer.Option(5, min=1, max=20, help="Maximum optimization iterations."),
    score_threshold: float = typer.Option(0.85, help="Stop when avg judge score >= this value."),
    population_size: int = typer.Option(3, min=1, max=5, help="Candidate revisions per iteration."),
    auto_apply: bool = typer.Option(False, "--auto-apply", help="Write promoted candidates to skill file automatically."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Run one iteration without writing any changes."),
) -> None:
    """Autonomously optimize a skill over multiple iterations using a candidate population.

    Unlike 'skills optimize' (one iteration, requires manual approval), this command
    runs a closed loop: generate candidates → evaluate → promote best → repeat.

    Default (no --auto-apply): candidates are saved to artifacts but the skill file is
    unchanged. Use 'skilllab skills apply' to commit the best candidate when ready.

    With --auto-apply: the best candidate is written to skill_path on every iteration
    that shows improvement, with the previous version archived to _history/.
    """
    from agent_skills_lab.self_improve.loop import run_autonomous_optimize

    settings = get_settings()
    task_suite = task_suite or settings.task_suite_path
    task_id_list = [t.strip() for t in task_ids.split(",") if t.strip()]
    tasks = [get_task_by_id(task_suite, tid) for tid in task_id_list]

    skill_name = parse_skill(skill_path).name
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    output_dir = settings.artifacts_root / "runs" / f"auto-optimize-{skill_name}-{ts}"

    console.print(f"[bold]Auto-optimizing[/bold] [cyan]{skill_name}[/cyan]")
    console.print(f"  Tasks:       {', '.join(task_id_list)}")
    console.print(f"  Max iters:   {max_iters}  |  Threshold: {score_threshold}  |  Population: {population_size}")
    console.print(f"  Auto-apply:  {'[green]yes[/green]' if auto_apply else '[yellow]no — candidates saved only[/yellow]'}")
    if dry_run:
        console.print("  [dim]Dry-run: one iteration, no writes.[/dim]")
    console.print()

    def _on_iter(iteration: int, best_score: float, candidates: list) -> None:
        promoted = sum(1 for c in candidates if c.was_promoted)
        console.print(
            f"  Iter {iteration:02d}: best score [bold]{best_score:.3f}[/bold]  "
            f"candidates={len(candidates)}  promoted={promoted}"
        )

    result = run_autonomous_optimize(
        skill_path=skill_path,
        tasks=tasks,
        settings=settings,
        max_iters=max_iters,
        score_threshold=score_threshold,
        population_size=population_size,
        auto_apply=auto_apply,
        output_dir=output_dir,
        dry_run=dry_run,
        on_iteration_complete=_on_iter,
    )

    # Score trajectory table
    traj_table = Table(title="Score Trajectory")
    traj_table.add_column("Iteration")
    traj_table.add_column("Score", justify="right")
    traj_table.add_column("Delta", justify="right")
    traj_table.add_column("Promoted", justify="right")
    for i, score in enumerate(result.score_trajectory):
        delta = score - result.score_trajectory[i - 1] if i > 0 else 0.0
        promoted_count = sum(1 for c in result.candidates if c.iteration == i and c.was_promoted)
        delta_color = "green" if delta > 0 else ("red" if delta < 0 else "white")
        traj_table.add_row(
            str(i),
            f"{score:.3f}",
            f"[{delta_color}]{delta:+.3f}[/{delta_color}]" if i > 0 else "—",
            str(promoted_count) if promoted_count else "—",
        )
    console.print(traj_table)

    score_delta = result.final_score - result.initial_score
    delta_color = "green" if score_delta >= 0 else "red"
    console.print(f"\nInitial score: [bold]{result.initial_score:.3f}[/bold]")
    console.print(f"Final score:   [bold]{result.final_score:.3f}[/bold]  ([{delta_color}]{score_delta:+.3f}[/{delta_color}])")
    converge_color = "green" if result.converged else "yellow"
    console.print(f"Converged:     [{converge_color}]{result.converged}[/{converge_color}]  ({result.convergence_reason})")

    # Save markdown report
    report = render_optimization_report(result)
    report_path = output_dir / "optimization_report.md"
    report_path.write_text(report, encoding="utf-8")
    console.print(f"\nArtifacts written to [bold]{output_dir}[/bold]")

    if not auto_apply:
        best_promoted = max(
            (c for c in result.candidates if c.was_promoted),
            key=lambda c: c.judge_score,
            default=None,
        )
        if best_promoted is not None:
            best_path = (
                output_dir
                / "candidates"
                / f"iter{best_promoted.iteration:02d}_candidate{best_promoted.candidate_index:02d}.md"
            )
            console.print(f"\n[bold yellow]── Apply best candidate (score={best_promoted.judge_score:.3f}) ──[/bold yellow]")
            console.print(f"  skilllab skills apply --candidate-path {best_path} --skill-path {skill_path}")
        else:
            console.print("\n[dim]No candidate improved on the initial score.[/dim]")


@skills_app.command("apply")
def skills_apply(
    candidate_path: Path = typer.Option(..., exists=True, help="Candidate skill file saved by 'skills optimize --dry-run'."),
    skill_path: Path = typer.Option(..., exists=True, help="Live skill file to update."),
) -> None:
    """Apply a saved candidate to the live skill file. Archives the current version first.

    Use after 'skilllab skills optimize --dry-run' when you decide the revision is worth keeping.
    Then run another --dry-run to continue iterating, or run a benchmark to confirm.
    """
    settings = get_settings()
    archive = _archive_skill(skill_path, settings.skill_dir, label="pre-apply")
    console.print(f"Archived current version to {archive}")
    skill_path.write_text(candidate_path.read_text(encoding="utf-8"), encoding="utf-8")
    console.print(f"[green]Applied {candidate_path.name} → {skill_path}[/green]")
    console.print("\nNext step options:")
    console.print(f"  Continue iterating: skilllab skills optimize --skill-path {skill_path} --task-id <task-id> --dry-run")
    console.print(f"  Confirm with benchmark: skilllab benchmark run --task-ids <task-id> --regimes no-skill,retrieved-skill")


@agents_app.command("auto-optimize")
def agents_auto_optimize(
    task_ids: str = typer.Option(..., help="Comma-separated task ids to optimize against."),
    task_suite: Path = typer.Option(None, help="Path to the task suite JSON."),
    max_iters: int = typer.Option(5, min=1, max=20, help="Maximum optimization iterations."),
    score_threshold: float = typer.Option(0.85, help="Stop when avg judge score >= this value."),
    population_size: int = typer.Option(3, min=1, max=5, help="Candidate configs per iteration."),
    auto_apply: bool = typer.Option(False, "--auto-apply", help="Persist best config to output_dir on each promotion."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Run one iteration without writing any changes."),
    initial_config: Path = typer.Option(None, help="Optional path to a JSON AgentConfig to start from."),
) -> None:
    """Autonomously optimize agent architecture for a given set of tasks.

    Searches over three dimensions of agent configuration:
      - system_prompt: how the agent is instructed to reason and respond
      - tool_names: which tools are available (subset of all registered tools)
      - max_steps: step budget before the agent is forced to produce a final answer

    A meta-agent reads failure traces and proposes candidate configurations.
    The best candidate (by avg judge score across all tasks) is promoted each iteration.

    This is Level 3 on the capability ladder — above skill text optimization (Level 2).
    Skills are not involved; the agent's core configuration is what changes.
    """
    from agent_skills_lab.self_improve.agent_loop import run_agent_optimize

    settings = get_settings()
    task_suite = task_suite or settings.task_suite_path
    task_id_list = [t.strip() for t in task_ids.split(",") if t.strip()]
    tasks = [get_task_by_id(task_suite, tid) for tid in task_id_list]

    # Load or build initial config
    config: AgentConfig
    if initial_config is not None:
        payload = json.loads(initial_config.read_text(encoding="utf-8"))
        config = AgentConfig.from_dict(payload)
        console.print(f"Loaded initial config [bold]{config.name}[/bold] from {initial_config}")
    else:
        config = AgentConfig.default(max_steps=settings.max_agent_steps)
        console.print("Starting from [bold]default[/bold] AgentConfig")

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    output_dir = settings.artifacts_root / "runs" / f"agent-optimize-{config.name}-{ts}"

    console.print(f"\n[bold]Agent Architecture Search[/bold]  (Level 3)")
    console.print(f"  Tasks:       {', '.join(task_id_list)}")
    console.print(f"  Max iters:   {max_iters}  |  Threshold: {score_threshold}  |  Population: {population_size}")
    console.print(f"  Auto-apply:  {'[green]yes[/green]' if auto_apply else '[yellow]no — configs saved only[/yellow]'}")
    if dry_run:
        console.print("  [dim]Dry-run: one iteration, no writes.[/dim]")
    console.print()

    def _on_iter(iteration: int, best_score: float, candidates: list) -> None:
        promoted = sum(1 for c in candidates if c.was_promoted)
        console.print(
            f"  Iter {iteration:02d}: best score [bold]{best_score:.3f}[/bold]  "
            f"candidates={len(candidates)}  promoted={promoted}"
        )

    result = run_agent_optimize(
        tasks=tasks,
        settings=settings,
        initial_config=config,
        max_iters=max_iters,
        score_threshold=score_threshold,
        population_size=population_size,
        auto_apply=auto_apply,
        output_dir=output_dir,
        dry_run=dry_run,
        on_iteration_complete=_on_iter,
    )

    # Score trajectory table
    traj_table = Table(title="Score Trajectory")
    traj_table.add_column("Iteration")
    traj_table.add_column("Score", justify="right")
    traj_table.add_column("Delta", justify="right")
    traj_table.add_column("Promoted", justify="right")
    for i, score in enumerate(result.score_trajectory):
        delta = score - result.score_trajectory[i - 1] if i > 0 else 0.0
        promoted_count = sum(1 for c in result.candidates if c.iteration == i and c.was_promoted)
        delta_color = "green" if delta > 0 else ("red" if delta < 0 else "white")
        traj_table.add_row(
            str(i),
            f"{score:.3f}",
            f"[{delta_color}]{delta:+.3f}[/{delta_color}]" if i > 0 else "—",
            str(promoted_count) if promoted_count else "—",
        )
    console.print(traj_table)

    score_delta = result.final_score - result.initial_score
    delta_color = "green" if score_delta >= 0 else "red"
    console.print(f"\nInitial score: [bold]{result.initial_score:.3f}[/bold]")
    console.print(f"Final score:   [bold]{result.final_score:.3f}[/bold]  ([{delta_color}]{score_delta:+.3f}[/{delta_color}])")
    converge_color = "green" if result.converged else "yellow"
    console.print(f"Converged:     [{converge_color}]{result.converged}[/{converge_color}]  ({result.convergence_reason})")

    # Print final config summary
    fc = result.final_config
    console.print(f"\n[bold]Final Config:[/bold] {fc.name}")
    console.print(f"  Tools:     {fc.tool_names}")
    console.print(f"  Max steps: {fc.max_steps}")
    prompt_preview = fc.system_prompt[:200].replace("\n", " ")
    console.print(f"  Prompt:    {prompt_preview}{'...' if len(fc.system_prompt) > 200 else ''}")

    final_config_path = output_dir / "final_config.json"
    console.print(f"\nArtifacts written to [bold]{output_dir}[/bold]")
    console.print(f"Final config:  [bold]{final_config_path}[/bold]")

    if not result.converged or result.convergence_reason != "threshold_met":
        console.print(f"\n[dim]To resume from the final config:[/dim]")
        console.print(f"  skilllab agents auto-optimize --task-ids {task_ids} --initial-config {final_config_path}")
