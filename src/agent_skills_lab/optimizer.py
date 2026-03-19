from __future__ import annotations

import json
import re
import time
import warnings as _warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage

from agent_skills_lab.config import Settings
from agent_skills_lab.models import build_chat_model, compute_cost, extract_usage
from agent_skills_lab.schemas import AgentConfig, AgentRunResult, BenchmarkTask, Skill, VALID_TOOL_NAMES
from agent_skills_lab.skills import parse_skill


def _extract_markdown_block(text: str) -> str:
    # Strip wrapping markdown code fences if the model wrapped the skill in ```...```
    stripped = re.sub(r"^```[a-z]*\n?", "", text.strip(), flags=re.MULTILINE)
    stripped = re.sub(r"\n?```$", "", stripped.strip(), flags=re.MULTILINE)
    match = re.search(r"---[\s\S]+", stripped)
    if not match:
        raise ValueError("No skill markdown found in optimizer response")
    return match.group(0).strip()


def draft_skill(name: str, description: str, brief: str, settings: Settings) -> tuple[str, dict[str, float]]:
    model = build_chat_model("optimizer", settings)
    started = time.perf_counter()
    response = model.invoke(
        [
            SystemMessage(
                content="Write a concise Claude Code-compatible skill. Return markdown only."
            ),
            HumanMessage(
                content=(
                    f"Create a skill with name '{name}', description '{description}'.\n"
                    f"Brief: {brief}\n"
                    "Requirements:\n"
                    "- Use YAML frontmatter with name and description.\n"
                    "- Keep it focused and concise.\n"
                    "- Prefer bullet rules over long paragraphs.\n"
                    "- Mention tools only if they materially change behavior.\n"
                    "- Return markdown only."
                )
            ),
        ]
    )
    latency = time.perf_counter() - started
    usage = extract_usage(response)
    metrics = {
        "latency_seconds": latency,
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "total_tokens": usage["total_tokens"],
        "cost_usd": compute_cost("optimizer", usage, settings),
    }
    text = response.content if isinstance(response.content, str) else str(response.content)
    return _extract_markdown_block(text), metrics


def propose_agent_config(
    task: BenchmarkTask,
    current_config: AgentConfig,
    baseline_run: AgentRunResult,
    current_run: AgentRunResult,
    settings: Settings,
) -> tuple[AgentConfig, dict[str, float]]:
    """Use a meta-agent to propose a new AgentConfig from trace evidence.

    Analyzes the failure mode in current_run (compared to baseline_run) and proposes
    targeted changes to system_prompt, tool_names, or max_steps. Returns a JSON-parsed
    AgentConfig. Falls back to a copy of current_config if JSON parsing fails.
    """
    model = build_chat_model("optimizer", settings)
    valid_tools_str = str(sorted(VALID_TOOL_NAMES))
    baseline_score = f"{baseline_run.judge.overall_score:.3f}" if baseline_run.judge else "n/a"
    current_score = f"{current_run.judge.overall_score:.3f}" if current_run.judge else "n/a"

    started = time.perf_counter()
    response = model.invoke(
        [
            SystemMessage(
                content=(
                    "You are an agent configuration optimizer. Analyze execution traces and "
                    "propose minimal, targeted improvements to the agent configuration. "
                    "Return JSON only — no prose, no markdown fences."
                )
            ),
            HumanMessage(
                content=(
                    f"## Task\n{task.user_request}\n\n"
                    f"## Current Agent Configuration\n"
                    f"Name: {current_config.name}\n"
                    f"System Prompt:\n{current_config.system_prompt}\n"
                    f"Tool Names: {current_config.tool_names}\n"
                    f"Max Steps: {current_config.max_steps}\n\n"
                    f"## Available Tools (choose ONLY from this list)\n{valid_tools_str}\n\n"
                    f"## Baseline Trace (no config, default agent)\n"
                    f"Final Answer: {baseline_run.final_answer[:400]}\n"
                    f"Tool Calls: {[e.name for e in baseline_run.tool_events]}\n"
                    f"Judge Score: {baseline_score}\n"
                    f"Judge Rationale: {baseline_run.judge.rationale if baseline_run.judge else 'n/a'}\n\n"
                    f"## Current Config Trace\n"
                    f"Final Answer: {current_run.final_answer[:400]}\n"
                    f"Tool Calls: {[e.name for e in current_run.tool_events]}\n"
                    f"Judge Score: {current_score}\n"
                    f"Judge Rationale: {current_run.judge.rationale if current_run.judge else 'n/a'}\n"
                    f"Warnings: {current_run.warnings}\n\n"
                    "## Instructions\n"
                    "Propose a revised agent configuration using the smallest change that should "
                    "improve future task success.\n"
                    "Constraints:\n"
                    "- system_prompt: keep under 300 words; preserve the research-agent persona; "
                    "add task-specific instructions if the trace shows a missing behavior\n"
                    "- tool_names: only remove a tool if the trace shows it caused confusion; "
                    "only add a tool if its absence caused a failure\n"
                    "- max_steps: increase only if warnings show the agent ran out of steps; "
                    "decrease only if the trace shows wasteful looping\n"
                    "- name: set to a short descriptive slug (e.g. 'focused-docs-v2')\n\n"
                    "Return JSON only, exactly this schema:\n"
                    '{"name": "string", "system_prompt": "string", '
                    '"tool_names": ["string", ...], "max_steps": integer}'
                )
            ),
        ]
    )
    latency = time.perf_counter() - started
    usage = extract_usage(response)
    metrics = {
        "latency_seconds": latency,
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "total_tokens": usage["total_tokens"],
        "cost_usd": compute_cost("optimizer", usage, settings),
    }
    text = response.content if isinstance(response.content, str) else str(response.content)

    try:
        cleaned = re.sub(r"^```[a-z]*\n?", "", text.strip(), flags=re.MULTILINE)
        cleaned = re.sub(r"\n?```$", "", cleaned.strip(), flags=re.MULTILINE)
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise ValueError("No JSON object found in optimizer response")
        payload = json.loads(match.group(0))
        proposed = AgentConfig.from_dict(payload)
        valid_tools = proposed.validated_tool_names()
        if not valid_tools:
            raise ValueError(f"Proposed tool_names {proposed.tool_names!r} contains no valid tools")
        proposed = AgentConfig(
            name=proposed.name or f"{current_config.name}-revised",
            system_prompt=proposed.system_prompt or current_config.system_prompt,
            tool_names=valid_tools,
            max_steps=max(1, min(proposed.max_steps, 20)),
        )
    except Exception as exc:
        _warnings.warn(f"propose_agent_config: JSON parse failed ({exc}), returning copy of current config")
        proposed = AgentConfig(
            name=f"{current_config.name}-fallback",
            system_prompt=current_config.system_prompt,
            tool_names=list(current_config.tool_names),
            max_steps=current_config.max_steps,
        )

    return proposed, metrics


def generate_agent_population(
    task: BenchmarkTask,
    current_config: AgentConfig,
    baseline_run: AgentRunResult,
    current_run: AgentRunResult,
    population_size: int,
    settings: Settings,
) -> list[tuple[AgentConfig, dict[str, float]]]:
    """Generate population_size independent AgentConfig candidates in parallel.

    Each candidate is produced by an independent call to propose_agent_config,
    creating diversity via LLM sampling. Returns list of (AgentConfig, metrics) tuples.
    """
    with ThreadPoolExecutor(max_workers=population_size) as executor:
        futures = [
            executor.submit(
                propose_agent_config, task, current_config, baseline_run, current_run, settings
            )
            for _ in range(population_size)
        ]
        return [future.result() for future in as_completed(futures)]


def generate_population(
    task: BenchmarkTask,
    skill_path: Path,
    baseline_run: AgentRunResult,
    skilled_run: AgentRunResult,
    population_size: int,
    settings: Settings,
) -> list[tuple[str, dict[str, float]]]:
    """Generate population_size independent candidate revisions in parallel.

    Each candidate is produced by an independent call to propose_skill_revision,
    creating natural diversity via LLM sampling rather than deterministic mutation.
    Returns a list of (skill_markdown, metrics_dict) tuples.
    """
    with ThreadPoolExecutor(max_workers=population_size) as executor:
        futures = [
            executor.submit(propose_skill_revision, task, skill_path, baseline_run, skilled_run, settings)
            for _ in range(population_size)
        ]
        return [future.result() for future in as_completed(futures)]


def propose_skill_revision(
    task: BenchmarkTask,
    skill_path: Path,
    baseline_run: AgentRunResult,
    skilled_run: AgentRunResult,
    settings: Settings,
) -> tuple[str, dict[str, float]]:
    current_skill = parse_skill(skill_path)
    model = build_chat_model("optimizer", settings)
    started = time.perf_counter()
    response = model.invoke(
        [
            SystemMessage(
                content="Revise the skill minimally using trace evidence. Return updated skill markdown only."
            ),
            HumanMessage(
                content=(
                    f"Task:\n{task.user_request}\n\n"
                    f"Current skill ({current_skill.path.name}):\n{skill_path.read_text(encoding='utf-8')}\n\n"
                    f"No-skill outcome:\n{baseline_run.final_answer}\n"
                    f"No-skill tool calls: {[event.name for event in baseline_run.tool_events]}\n"
                    f"No-skill judge rationale: {baseline_run.judge.rationale if baseline_run.judge else 'n/a'}\n\n"
                    f"Single-skill outcome:\n{skilled_run.final_answer}\n"
                    f"Single-skill tool calls: {[event.name for event in skilled_run.tool_events]}\n"
                    f"Single-skill judge rationale: {skilled_run.judge.rationale if skilled_run.judge else 'n/a'}\n\n"
                    "Revise the skill with the smallest change that should improve future task success.\n"
                    "Constraints:\n"
                    "- Preserve Claude Code frontmatter format.\n"
                    "- Keep the skill concise.\n"
                    "- Do not broaden the skill into a giant checklist.\n"
                    "- Mention the missing behavior explicitly if the trace shows it.\n"
                    "- Return markdown only."
                )
            ),
        ]
    )
    latency = time.perf_counter() - started
    usage = extract_usage(response)
    metrics = {
        "latency_seconds": latency,
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "total_tokens": usage["total_tokens"],
        "cost_usd": compute_cost("optimizer", usage, settings),
    }
    text = response.content if isinstance(response.content, str) else str(response.content)
    return _extract_markdown_block(text), metrics

