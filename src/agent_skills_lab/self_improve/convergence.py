from __future__ import annotations


def check_convergence(
    score_trajectory: list[float],
    score_threshold: float,
    min_delta: float = 0.01,
    patience: int = 2,
) -> tuple[bool, str]:
    """Return (converged, reason) given the running score history.

    Convergence is declared when:
    - "threshold_met": latest score >= score_threshold
    - "no_improvement": the last `patience` iterations each improved by < min_delta

    The initial score (iteration 0) is included in score_trajectory, so
    len(score_trajectory) == iterations_completed + 1.
    """
    if not score_trajectory:
        return False, ""

    if score_trajectory[-1] >= score_threshold:
        return True, "threshold_met"

    if len(score_trajectory) > patience:
        recent_deltas = [
            score_trajectory[i] - score_trajectory[i - 1]
            for i in range(-patience, 0)
        ]
        if all(delta < min_delta for delta in recent_deltas):
            return True, "no_improvement"

    return False, ""
