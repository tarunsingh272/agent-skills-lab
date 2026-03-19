from __future__ import annotations

import json
import re
import time

from langchain_core.messages import HumanMessage, SystemMessage

from agent_skills_lab.config import Settings
from agent_skills_lab.models import build_chat_model, compute_cost, extract_usage
from agent_skills_lab.schemas import BenchmarkTask, JudgeResult, ToolEvent


def _extract_json(text: str) -> dict[str, object]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("No JSON object found in judge response")
    return json.loads(match.group(0))


def deterministic_issues(
    task: BenchmarkTask,
    answer: str,
    tool_events: list[ToolEvent] | None = None,
    selected_skills: list[str] | None = None,
) -> list[str]:
    issues: list[str] = []
    tool_events = tool_events or []
    selected_skills = selected_skills or []

    # Output format checks
    if task.required_json_keys:
        try:
            payload = json.loads(answer)
        except json.JSONDecodeError:
            issues.append("Answer is not valid JSON.")
        else:
            missing = [key for key in task.required_json_keys if key not in payload]
            if missing:
                issues.append(f"Missing JSON keys: {', '.join(missing)}.")

    if task.max_words is not None:
        word_count = len(answer.split())
        if word_count > task.max_words:
            issues.append(f"Answer exceeds max_words ({word_count} > {task.max_words}).")

    if "YAML frontmatter" in task.user_request:
        if not answer.lstrip().startswith("---"):
            issues.append("Skill draft is missing YAML frontmatter.")

    # Process goal: required tool calls must appear in the trace
    if task.required_tool_calls:
        called = {e.name for e in tool_events}
        missing_tools = [t for t in task.required_tool_calls if t not in called]
        if missing_tools:
            issues.append(f"[process] Required tool(s) not called: {', '.join(missing_tools)}.")

    # Process goal: forbidden tool calls must not appear in the trace
    if task.forbidden_tool_calls:
        called = {e.name for e in tool_events}
        used_forbidden = [t for t in task.forbidden_tool_calls if t in called]
        if used_forbidden:
            issues.append(f"[process] Forbidden tool(s) called: {', '.join(used_forbidden)}.")

    # Negative control: wrong skills must not be selected for this task
    if task.should_not_select_skills and selected_skills:
        wrong = [s for s in selected_skills if s in task.should_not_select_skills]
        if wrong:
            issues.append(f"[skill-precision] Wrong skill(s) selected: {', '.join(wrong)}.")

    return issues


def judge_answer(
    task: BenchmarkTask,
    answer: str,
    tool_events: list[ToolEvent],
    settings: Settings,
    selected_skills: list[str] | None = None,
) -> JudgeResult:
    issues = deterministic_issues(task, answer, tool_events, selected_skills)
    judge = build_chat_model("judge", settings)

    prompt = f"""
You are evaluating an agent benchmark run.

Task:
{task.user_request}

Reference answer:
{task.reference_answer}

Rubric:
- {'\n- '.join(task.rubric)}

Observed tool calls:
{', '.join(event.name for event in tool_events) or 'none'}

Candidate answer:
{answer}

Return JSON only with:
{{
  "accuracy": float between 0 and 1,
  "completeness": float between 0 and 1,
  "tool_use": float between 0 and 1,
  "passed": boolean,
  "rationale": "short explanation"
}}
"""
    started = time.perf_counter()
    try:
        response = judge.invoke(
            [
                SystemMessage(
                    content="Evaluate the answer against the reference and rubric. Be strict and concise."
                ),
                HumanMessage(content=prompt),
            ]
        )
        latency = time.perf_counter() - started
        text = response.content if isinstance(response.content, str) else str(response.content)
        payload = _extract_json(text)
        usage = extract_usage(response)
        return JudgeResult(
            accuracy=float(payload["accuracy"]),
            completeness=float(payload["completeness"]),
            tool_use=float(payload["tool_use"]),
            passed=bool(payload["passed"]) and not issues,
            rationale=str(payload["rationale"]),
            deterministic_issues=issues,
            latency_seconds=latency,
            input_tokens=usage["input_tokens"],
            output_tokens=usage["output_tokens"],
            total_tokens=usage["total_tokens"],
            cost_usd=compute_cost("judge", usage, settings),
        )
    except Exception as exc:  # pragma: no cover - depends on external provider state
        latency = time.perf_counter() - started
        return JudgeResult(
            accuracy=0.0,
            completeness=0.0,
            tool_use=0.0,
            passed=False,
            rationale=f"Judge execution failed: {type(exc).__name__}: {exc}",
            deterministic_issues=issues or ["Judge execution failed."],
            latency_seconds=latency,
        )
