from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    provider: str
    llm_model: str
    judge_model: str
    optimizer_model: str
    skill_selector: str
    top_k_skills: int
    max_agent_steps: int
    langsmith_tracing: bool
    langsmith_project: str
    model_input_price_per_1m: float
    model_output_price_per_1m: float
    judge_input_price_per_1m: float
    judge_output_price_per_1m: float
    optimizer_input_price_per_1m: float
    optimizer_output_price_per_1m: float

    @property
    def skill_dir(self) -> Path:
        return PROJECT_ROOT / ".claude" / "skills"

    @property
    def task_suite_path(self) -> Path:
        return PROJECT_ROOT / "data" / "tasks" / "default_tasks.json"

    @property
    def document_root(self) -> Path:
        return PROJECT_ROOT / "data" / "documents"

    @property
    def artifacts_root(self) -> Path:
        return PROJECT_ROOT / "artifacts"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        provider=os.getenv("LLM_PROVIDER", "openai").lower(),
        llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        judge_model=os.getenv("JUDGE_MODEL", os.getenv("LLM_MODEL", "gpt-4o-mini")),
        optimizer_model=os.getenv("OPTIMIZER_MODEL", os.getenv("LLM_MODEL", "gpt-4o-mini")),
        skill_selector=os.getenv("SKILL_SELECTOR", "heuristic").lower(),
        top_k_skills=int(os.getenv("TOP_K_SKILLS", "2")),
        max_agent_steps=int(os.getenv("MAX_AGENT_STEPS", "8")),
        langsmith_tracing=_env_bool("LANGSMITH_TRACING", False),
        langsmith_project=os.getenv("LANGSMITH_PROJECT", "agent-skills-lab"),
        model_input_price_per_1m=float(os.getenv("MODEL_INPUT_PRICE_PER_1M", "0")),
        model_output_price_per_1m=float(os.getenv("MODEL_OUTPUT_PRICE_PER_1M", "0")),
        judge_input_price_per_1m=float(os.getenv("JUDGE_INPUT_PRICE_PER_1M", "0")),
        judge_output_price_per_1m=float(os.getenv("JUDGE_OUTPUT_PRICE_PER_1M", "0")),
        optimizer_input_price_per_1m=float(os.getenv("OPTIMIZER_INPUT_PRICE_PER_1M", "0")),
        optimizer_output_price_per_1m=float(os.getenv("OPTIMIZER_OUTPUT_PRICE_PER_1M", "0")),
    )

