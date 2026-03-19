from __future__ import annotations

from agent_skills_lab.schemas import AgentConfigResult, CandidateResult


def select_best(candidates: list[CandidateResult], current_score: float) -> CandidateResult | None:
    """Return the candidate with the highest judge_score that strictly exceeds current_score.

    Returns None if no candidate improves on the current score (no promotion warranted).
    """
    better = [c for c in candidates if c.judge_score > current_score]
    if not better:
        return None
    return max(better, key=lambda c: c.judge_score)


def select_best_config(
    candidates: list[AgentConfigResult],
    current_score: float,
) -> AgentConfigResult | None:
    """Return the AgentConfigResult with the highest judge_score that strictly exceeds current_score.

    Returns None if no candidate improves on the current score (no promotion warranted).
    """
    better = [c for c in candidates if c.judge_score > current_score]
    if not better:
        return None
    return max(better, key=lambda c: c.judge_score)
