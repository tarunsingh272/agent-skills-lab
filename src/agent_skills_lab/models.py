from __future__ import annotations

from typing import Any

from agent_skills_lab.config import Settings


def build_chat_model(role: str, settings: Settings):
    model_name = {
        "agent": settings.llm_model,
        "judge": settings.judge_model,
        "optimizer": settings.optimizer_model,
    }[role]

    if settings.provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model_name, temperature=0)

    if settings.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model_name, temperature=0)

    if settings.provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=model_name, temperature=0)

    raise ValueError(f"Unsupported provider: {settings.provider}")


def _price_for_role(role: str, settings: Settings) -> tuple[float, float]:
    if role == "agent":
        return settings.model_input_price_per_1m, settings.model_output_price_per_1m
    if role == "judge":
        return settings.judge_input_price_per_1m, settings.judge_output_price_per_1m
    return settings.optimizer_input_price_per_1m, settings.optimizer_output_price_per_1m


def extract_usage(message: Any) -> dict[str, int]:
    usage = getattr(message, "usage_metadata", None) or {}
    if usage:
        input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or (input_tokens + output_tokens))
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
        }

    metadata = getattr(message, "response_metadata", None) or {}
    token_usage = metadata.get("token_usage") or metadata.get("usage") or {}
    input_tokens = int(
        token_usage.get("prompt_tokens")
        or token_usage.get("input_tokens")
        or token_usage.get("inputTokenCount")
        or 0
    )
    output_tokens = int(
        token_usage.get("completion_tokens")
        or token_usage.get("output_tokens")
        or token_usage.get("outputTokenCount")
        or 0
    )
    total_tokens = int(token_usage.get("total_tokens") or (input_tokens + output_tokens))
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }


def compute_cost(role: str, usage: dict[str, int], settings: Settings) -> float:
    input_price, output_price = _price_for_role(role, settings)
    return (
        usage["input_tokens"] / 1_000_000 * input_price
        + usage["output_tokens"] / 1_000_000 * output_price
    )

