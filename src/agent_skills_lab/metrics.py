from __future__ import annotations

import statistics
from collections import defaultdict
from typing import TYPE_CHECKING

from agent_skills_lab.schemas import AgentRunResult

if TYPE_CHECKING:
    from agent_skills_lab.schemas import OptimizationRun


def aggregate_runs(runs: list[AgentRunResult]) -> dict[str, dict[str, float]]:
    grouped: dict[str, list[AgentRunResult]] = defaultdict(list)
    for run in runs:
        grouped[run.regime].append(run)

    summary: dict[str, dict[str, float]] = {}
    for regime, items in grouped.items():
        # skill_precision: fraction of runs with no wrong-skill-selected issues
        def _has_skill_precision_issue(item: AgentRunResult) -> bool:
            if not item.judge:
                return False
            return any("[skill-precision]" in i for i in item.judge.deterministic_issues)

        # process_goal_pass_rate: fraction of runs with no process-goal issues
        def _has_process_issue(item: AgentRunResult) -> bool:
            if not item.judge:
                return False
            return any("[process]" in i for i in item.judge.deterministic_issues)

        summary[regime] = {
            "task_count": float(len(items)),
            "success_rate": sum(1 for item in items if item.passed) / len(items),
            "avg_judge_score": sum(item.judge.overall_score for item in items if item.judge) / len(items),
            "avg_input_tokens": sum(item.input_tokens for item in items) / len(items),
            "avg_output_tokens": sum(item.output_tokens for item in items) / len(items),
            "avg_total_cost_usd": sum(item.total_cost_usd + (item.judge.cost_usd if item.judge else 0.0) for item in items) / len(items),
            "median_latency_seconds": statistics.median(item.latency_seconds for item in items),
            "avg_tool_calls": sum(item.tool_calls for item in items) / len(items),
            "tool_efficiency": (
                sum(1 for item in items if item.passed) / max(sum(item.tool_calls for item in items), 1)
            ),
            "skill_precision": sum(1 for item in items if not _has_skill_precision_issue(item)) / len(items),
            "process_goal_pass_rate": sum(1 for item in items if not _has_process_issue(item)) / len(items),
        }
    return summary


def context_savings(summary: dict[str, dict[str, float]], candidate: str, reference: str) -> dict[str, float]:
    candidate_tokens = summary[candidate]["avg_input_tokens"]
    reference_tokens = summary[reference]["avg_input_tokens"]
    delta = reference_tokens - candidate_tokens
    percent = (delta / reference_tokens * 100.0) if reference_tokens else 0.0
    return {
        "token_delta": delta,
        "percent_savings": percent,
    }


def ablation_delta(
    summary: dict[str, dict[str, float]],
    baseline_regime: str = "full-library",
) -> list[dict[str, object]]:
    """For each ablation regime (keys starting with 'ablate-'), compute the delta
    in success_rate and avg_judge_score relative to baseline_regime.
    Returns list sorted by success_rate_delta ascending (most harmful skill first)."""
    baseline = summary.get(baseline_regime)
    if not baseline:
        return []
    deltas: list[dict[str, object]] = []
    for regime, metrics in summary.items():
        if not regime.startswith("ablate-"):
            continue
        skill_name = regime[len("ablate-"):]
        deltas.append({
            "dropped_skill": skill_name,
            "success_rate_delta": metrics["success_rate"] - baseline["success_rate"],
            "judge_score_delta": metrics["avg_judge_score"] - baseline["avg_judge_score"],
        })
    deltas.sort(key=lambda d: d["success_rate_delta"])  # type: ignore[arg-type]
    return deltas


def render_markdown_summary(summary: dict[str, dict[str, float]]) -> str:
    lines = [
        "# Benchmark Summary",
        "",
        "| Regime | Success Rate | Avg Judge Score | Process Goal | Skill Precision | Avg Input Tokens | Avg Output Tokens | Avg Cost (USD) | Median Latency (s) | Avg Tool Calls |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for regime, metrics in summary.items():
        lines.append(
            f"| {regime} | "
            f"{metrics['success_rate']:.2f} | "
            f"{metrics['avg_judge_score']:.2f} | "
            f"{metrics['process_goal_pass_rate']:.2f} | "
            f"{metrics['skill_precision']:.2f} | "
            f"{metrics['avg_input_tokens']:.0f} | "
            f"{metrics['avg_output_tokens']:.0f} | "
            f"{metrics['avg_total_cost_usd']:.5f} | "
            f"{metrics['median_latency_seconds']:.2f} | "
            f"{metrics['avg_tool_calls']:.2f} |"
        )
    if "retrieved-skill" in summary and "full-library" in summary:
        savings = context_savings(summary, "retrieved-skill", "full-library")
        lines.extend(
            [
                "",
                "## Context Savings",
                "",
                f"- Retrieved-skill saves {savings['token_delta']:.0f} average input tokens versus full-library.",
                f"- That is a {savings['percent_savings']:.2f}% reduction in prompt context.",
            ]
        )
    return "\n".join(lines)


def render_optimization_report(result: "OptimizationRun") -> str:
    """Render a markdown report summarising an autonomous optimization run."""
    score_delta = result.final_score - result.initial_score
    delta_sign = "+" if score_delta >= 0 else ""
    lines = [
        f"# Optimization Report: {result.skill_name}",
        "",
        f"- **Tasks:** {', '.join(result.task_ids)}",
        f"- **Iterations run:** {result.iterations_run} / {result.max_iters}",
        f"- **Converged:** {'Yes' if result.converged else 'No'} ({result.convergence_reason})",
        f"- **Score:** {result.initial_score:.3f} → {result.final_score:.3f} ({delta_sign}{score_delta:.3f})",
        f"- **Auto-apply:** {'Yes' if result.auto_apply else 'No'}",
        "",
        "## Score Trajectory",
        "",
        "| Iteration | Score | Delta | Promoted Candidates |",
        "| --- | ---: | ---: | ---: |",
    ]
    for i, score in enumerate(result.score_trajectory):
        delta = score - result.score_trajectory[i - 1] if i > 0 else 0.0
        promoted = sum(1 for c in result.candidates if c.iteration == i and c.was_promoted)
        delta_str = f"{delta:+.3f}" if i > 0 else "—"
        lines.append(f"| {i} | {score:.3f} | {delta_str} | {promoted if promoted else '—'} |")

    if result.candidates:
        lines.extend(
            [
                "",
                "## Candidate Details",
                "",
                "| Iter | Cand | Score | Passed | Promoted | Rationale (truncated) |",
                "| --- | --- | ---: | :---: | :---: | --- |",
            ]
        )
        for c in result.candidates:
            rationale = c.judge_rationale[:80] + ("..." if len(c.judge_rationale) > 80 else "")
            lines.append(
                f"| {c.iteration} | {c.candidate_index} | {c.judge_score:.3f} | "
                f"{'✓' if c.passed else '✗'} | "
                f"{'★' if c.was_promoted else '—'} | "
                f"{rationale} |"
            )

    return "\n".join(lines)

