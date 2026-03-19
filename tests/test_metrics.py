from agent_skills_lab.metrics import context_savings


def test_context_savings():
    summary = {
        "retrieved-skill": {"avg_input_tokens": 7480},
        "full-library": {"avg_input_tokens": 10440},
    }
    result = context_savings(summary, "retrieved-skill", "full-library")
    assert result["token_delta"] == 2960
    assert round(result["percent_savings"], 2) == 28.35

