from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, TYPE_CHECKING

# Default system prompt for AgentConfig.default() — mirrors BASE_SYSTEM_PROMPT in agent.py
_DEFAULT_SYSTEM_PROMPT = """\
You are a benchmarked research agent.

Solve the user's task with the provided tools.
Use tools before guessing.
If the user asks for JSON, return valid JSON only.
If the user asks for markdown only, return markdown only.
Cite document paths when you rely on local files."""

VALID_TOOL_NAMES: frozenset[str] = frozenset(
    {"search_documents", "read_document", "list_documents", "calculator"}
)


@dataclass
class Skill:
    name: str
    description: str
    body: str
    path: Path
    tools: list[str] = field(default_factory=list)
    score: float = 0.0

    def to_prompt_block(self) -> str:
        tools = ", ".join(self.tools) if self.tools else "inherit"
        return (
            f"## Skill: {self.name}\n"
            f"Description: {self.description}\n"
            f"Tools: {tools}\n\n"
            f"{self.body.strip()}"
        )


@dataclass
class BenchmarkTask:
    id: str
    title: str
    user_request: str
    reference_answer: str
    rubric: list[str]
    required_json_keys: list[str] = field(default_factory=list)
    max_words: int | None = None
    suggested_skill_names: list[str] = field(default_factory=list)
    # Process goal graders: deterministic tool call enforcement
    required_tool_calls: list[str] = field(default_factory=list)
    forbidden_tool_calls: list[str] = field(default_factory=list)
    # Negative controls: skills that must NOT be selected for this task
    should_not_select_skills: list[str] = field(default_factory=list)


@dataclass
class ToolEvent:
    name: str
    arguments: dict[str, Any]
    latency_seconds: float
    output_preview: str
    error: str | None = None


@dataclass
class ModelEvent:
    model: str
    latency_seconds: float
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost_usd: float
    stop_reason: str | None
    tool_call_names: list[str] = field(default_factory=list)
    content_preview: str = ""


@dataclass
class JudgeResult:
    accuracy: float
    completeness: float
    tool_use: float
    passed: bool
    rationale: str
    deterministic_issues: list[str] = field(default_factory=list)
    latency_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def overall_score(self) -> float:
        base = (self.accuracy * 0.6) + (self.completeness * 0.25) + (self.tool_use * 0.15)
        if self.deterministic_issues:
            return max(0.0, base - 0.2)
        return base


@dataclass
class AgentRunResult:
    task_id: str
    task_title: str
    regime: str
    final_answer: str
    model_name: str
    selected_skills: list[str]
    selected_skill_scores: dict[str, float]
    model_events: list[ModelEvent]
    tool_events: list[ToolEvent]
    warnings: list[str] = field(default_factory=list)
    judge: JudgeResult | None = None

    @property
    def input_tokens(self) -> int:
        return sum(event.input_tokens for event in self.model_events)

    @property
    def output_tokens(self) -> int:
        return sum(event.output_tokens for event in self.model_events)

    @property
    def total_tokens(self) -> int:
        return sum(event.total_tokens for event in self.model_events)

    @property
    def total_cost_usd(self) -> float:
        return sum(event.cost_usd for event in self.model_events)

    @property
    def latency_seconds(self) -> float:
        return sum(event.latency_seconds for event in self.model_events) + sum(
            event.latency_seconds for event in self.tool_events
        )

    @property
    def tool_calls(self) -> int:
        return len(self.tool_events)

    @property
    def passed(self) -> bool:
        return bool(self.judge and self.judge.passed)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["input_tokens"] = self.input_tokens
        payload["output_tokens"] = self.output_tokens
        payload["total_tokens"] = self.total_tokens
        payload["total_cost_usd"] = self.total_cost_usd
        payload["latency_seconds"] = self.latency_seconds
        payload["tool_calls"] = self.tool_calls
        payload["passed"] = self.passed
        if self.judge is not None:
            payload["judge_score"] = self.judge.overall_score
        return payload


@dataclass
class CandidateResult:
    iteration: int
    candidate_index: int
    skill_text: str
    judge_score: float
    passed: bool
    judge_rationale: str
    was_promoted: bool


@dataclass
class OptimizationRun:
    skill_name: str
    skill_path: str
    task_ids: list[str]
    max_iters: int
    score_threshold: float
    population_size: int
    auto_apply: bool
    iterations_run: int
    converged: bool
    convergence_reason: str  # "threshold_met", "no_improvement", "max_iters"
    initial_score: float
    final_score: float
    score_trajectory: list[float]
    candidates: list[CandidateResult]
    final_skill_text: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AgentConfig:
    """Declarative configuration for a BenchmarkAgent instance.

    Captures the three variable dimensions of agent architecture:
    - system_prompt: the base instruction set the agent reasons from
    - tool_names: which tools are exposed (subset of VALID_TOOL_NAMES)
    - max_steps: step budget before the agent is forced to answer

    This is the unit of search in Level 3 autonomous agent optimization.
    """

    name: str
    system_prompt: str
    tool_names: list[str]
    max_steps: int

    @classmethod
    def default(cls, max_steps: int = 8) -> "AgentConfig":
        return cls(
            name="default",
            system_prompt=_DEFAULT_SYSTEM_PROMPT,
            tool_names=["search_documents", "read_document", "list_documents", "calculator"],
            max_steps=max_steps,
        )

    def validated_tool_names(self) -> list[str]:
        """Return only tool names that exist in VALID_TOOL_NAMES."""
        return [t for t in self.tool_names if t in VALID_TOOL_NAMES]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentConfig":
        return cls(
            name=str(data["name"]),
            system_prompt=str(data["system_prompt"]),
            tool_names=[str(t) for t in data.get("tool_names", list(VALID_TOOL_NAMES))],
            max_steps=int(data.get("max_steps", 8)),
        )


@dataclass
class AgentConfigResult:
    """Evaluation result for a single candidate AgentConfig in the optimization loop."""

    iteration: int
    candidate_index: int
    agent_config: AgentConfig
    judge_score: float
    passed: bool
    judge_rationale: str
    was_promoted: bool


@dataclass
class AgentOptimizationRun:
    """Full record of a Level 3 autonomous agent optimization run."""

    task_ids: list[str]
    initial_config_name: str
    max_iters: int
    score_threshold: float
    population_size: int
    auto_apply: bool
    iterations_run: int
    converged: bool
    convergence_reason: str  # "threshold_met", "no_improvement", "max_iters"
    initial_score: float
    final_score: float
    score_trajectory: list[float]
    candidates: list[AgentConfigResult]
    final_config: AgentConfig

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

