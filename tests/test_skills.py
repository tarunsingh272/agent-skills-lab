import pytest

from pathlib import Path

from agent_skills_lab.skills import lint_skill, parse_skill
from agent_skills_lab.tools import calculator_impl


def test_parse_skill():
    skill = parse_skill(
        Path("/Users/tarunsingh/aiml/gen_ai/agent-skills-lab/.claude/agents/pricing-auditor.md")
    )
    assert skill.name == "pricing-auditor"
    assert "token-cost analysis" in skill.description


def test_lint_skill():
    report = lint_skill(
        Path("/Users/tarunsingh/aiml/gen_ai/agent-skills-lab/.claude/agents/skill-author.md")
    )
    assert report["issue_count"] >= 0


def test_calculator_impl():
    assert float(calculator_impl("(10440-7480)/10440*100")) == pytest.approx(28.352490421455936)
