from __future__ import annotations

import time
from typing import Annotated
from typing_extensions import TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from agent_skills_lab.config import Settings
from agent_skills_lab.models import build_chat_model, compute_cost, extract_usage
from agent_skills_lab.schemas import AgentConfig, AgentRunResult, BenchmarkTask, ModelEvent, Skill, ToolEvent
from agent_skills_lab.skills import load_skills, select_skills
from agent_skills_lab.tools import build_tools


class GraphState(TypedDict):
    messages: Annotated[list, add_messages]
    step_count: int


BASE_SYSTEM_PROMPT = """
You are a benchmarked research agent.

Solve the user's task with the provided tools.
Use tools before guessing.
If the user asks for JSON, return valid JSON only.
If the user asks for markdown only, return markdown only.
Cite document paths when you rely on local files.
""".strip()


class BenchmarkAgent:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model = build_chat_model("agent", settings)
        self.skills = load_skills(settings.skill_dir)
        self.tools = build_tools(settings.document_root)
        self.tool_map = {tool.name: tool for tool in self.tools}

    def _select_skills(
        self,
        task: BenchmarkTask,
        regime: str,
        top_k: int | None = None,
        override_skills: list[Skill] | None = None,
    ) -> list[Skill]:
        if override_skills is not None:
            return override_skills
        if regime == "no-skill":
            return []
        if regime == "full-library":
            return self.skills
        if regime == "retrieved-skill":
            return select_skills(
                query=task.user_request,
                skills=self.skills,
                strategy=self.settings.skill_selector,
                top_k=top_k or self.settings.top_k_skills,
            )
        raise ValueError(f"Unknown regime: {regime}")

    def _system_prompt(self, selected_skills: list[Skill], base_prompt: str | None = None) -> str:
        effective_base = base_prompt if base_prompt is not None else BASE_SYSTEM_PROMPT
        if not selected_skills:
            return effective_base
        skill_blocks = "\n\n".join(skill.to_prompt_block() for skill in selected_skills)
        return f"{effective_base}\n\nRelevant skills:\n\n{skill_blocks}"

    def run_task(
        self,
        task: BenchmarkTask,
        regime: str,
        top_k: int | None = None,
        override_skills: list[Skill] | None = None,
        agent_config: AgentConfig | None = None,
    ) -> AgentRunResult:
        selected_skills = self._select_skills(task, regime, top_k=top_k, override_skills=override_skills)

        # Resolve effective configuration — agent_config overrides settings defaults
        if agent_config is not None:
            effective_tool_names = set(agent_config.validated_tool_names())
            effective_max_steps = agent_config.max_steps
            effective_base_prompt: str | None = agent_config.system_prompt
        else:
            effective_tool_names = set(self.tool_map.keys())
            effective_max_steps = self.settings.max_agent_steps
            effective_base_prompt = None  # _system_prompt will use BASE_SYSTEM_PROMPT

        effective_tools = [t for t in self.tools if t.name in effective_tool_names]
        effective_tool_map = {t.name: t for t in effective_tools}

        warnings: list[str] = []
        model_events: list[ModelEvent] = []
        tool_events: list[ToolEvent] = []
        llm_with_tools = self.model.bind_tools(effective_tools)

        def call_model(state: GraphState):
            started = time.perf_counter()
            response = llm_with_tools.invoke(state["messages"])
            latency = time.perf_counter() - started
            usage = extract_usage(response)
            stop_reason = None
            response_metadata = getattr(response, "response_metadata", None) or {}
            if "stop_reason" in response_metadata:
                stop_reason = response_metadata["stop_reason"]
            elif "finish_reason" in response_metadata:
                stop_reason = response_metadata["finish_reason"]
            tool_call_names = [call["name"] for call in getattr(response, "tool_calls", [])]
            content = response.content if isinstance(response.content, str) else str(response.content)
            model_events.append(
                ModelEvent(
                    model=self.settings.llm_model,
                    latency_seconds=latency,
                    input_tokens=usage["input_tokens"],
                    output_tokens=usage["output_tokens"],
                    total_tokens=usage["total_tokens"],
                    cost_usd=compute_cost("agent", usage, self.settings),
                    stop_reason=stop_reason,
                    tool_call_names=tool_call_names,
                    content_preview=content[:240],
                )
            )
            return {"messages": [response], "step_count": state["step_count"] + 1}

        def run_tools(state: GraphState):
            last_message = state["messages"][-1]
            tool_messages: list[ToolMessage] = []
            for call in getattr(last_message, "tool_calls", []):
                tool = effective_tool_map.get(call["name"])
                if tool is None:
                    tool_events.append(ToolEvent(
                        name=call["name"], arguments={}, latency_seconds=0.0,
                        output_preview="", error="tool_not_in_config",
                    ))
                    tool_messages.append(ToolMessage(
                        content=f"Tool '{call['name']}' is not available in this agent configuration.",
                        tool_call_id=call["id"], name=call["name"],
                    ))
                    continue
                arguments = call.get("args", {}) or {}
                started = time.perf_counter()
                try:
                    output = tool.invoke(arguments)
                    error = None
                except Exception as exc:  # pragma: no cover - surfaced in trace
                    output = f"Tool error: {exc}"
                    error = str(exc)
                latency = time.perf_counter() - started
                tool_events.append(
                    ToolEvent(
                        name=call["name"],
                        arguments=arguments,
                        latency_seconds=latency,
                        output_preview=str(output)[:240],
                        error=error,
                    )
                )
                tool_messages.append(
                    ToolMessage(
                        content=str(output),
                        tool_call_id=call["id"],
                        name=call["name"],
                    )
                )
            return {"messages": tool_messages}

        def route_after_model(state: GraphState):
            last_message = state["messages"][-1]
            if isinstance(last_message, AIMessage) and getattr(last_message, "tool_calls", []):
                if state["step_count"] >= effective_max_steps:
                    warnings.append("Max agent steps reached while tool calls were still pending.")
                    return END
                return "tools"
            return END

        graph = StateGraph(GraphState)
        graph.add_node("model", call_model)
        graph.add_node("tools", run_tools)
        graph.add_edge(START, "model")
        graph.add_conditional_edges("model", route_after_model, {"tools": "tools", END: END})
        graph.add_edge("tools", "model")
        app = graph.compile()

        initial_messages = [
            SystemMessage(content=self._system_prompt(selected_skills, base_prompt=effective_base_prompt)),
            HumanMessage(content=task.user_request),
        ]
        final_answer = ""
        try:
            final_state = app.invoke({"messages": initial_messages, "step_count": 0})
            for message in reversed(final_state["messages"]):
                if isinstance(message, AIMessage):
                    content = message.content if isinstance(message.content, str) else str(message.content)
                    if content.strip():
                        final_answer = content
                        break
        except Exception as exc:  # pragma: no cover - depends on external provider state
            warnings.append(f"Agent execution failed: {type(exc).__name__}: {exc}")

        if not final_answer:
            warnings.append("Model produced no final answer.")

        return AgentRunResult(
            task_id=task.id,
            task_title=task.title,
            regime=regime,
            final_answer=final_answer,
            model_name=self.settings.llm_model,
            selected_skills=[skill.name for skill in selected_skills],
            selected_skill_scores={skill.name: skill.score for skill in selected_skills},
            model_events=model_events,
            tool_events=tool_events,
            warnings=warnings,
        )
