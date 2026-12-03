"""LangGraph state-graph orchestrator for the autonomous QA lifecycle (Section 17)."""

from __future__ import annotations

from typing import Any, Callable, TypedDict

from langgraph.graph import END, StateGraph


class AgentGraphState(TypedDict, total=False):
    step: int
    max_steps: int
    observation: dict[str, Any]
    decision: dict[str, Any]
    action_result: dict[str, Any]
    goals_completed: bool
    terminal_status: str | None


def build_agent_state_graph(
    observe_fn: Callable[[AgentGraphState], dict[str, Any]],
    decide_fn: Callable[[AgentGraphState], dict[str, Any]],
    act_fn: Callable[[AgentGraphState], dict[str, Any]],
    verify_fn: Callable[[AgentGraphState], dict[str, Any]],
):
    """Compile a LangGraph StateGraph for OBSERVE -> DECIDE -> ACT -> VERIFY."""
    graph = StateGraph(AgentGraphState)
    graph.add_node("observe", observe_fn)
    graph.add_node("decide", decide_fn)
    graph.add_node("act", act_fn)
    graph.add_node("verify", verify_fn)

    graph.set_entry_point("observe")
    graph.add_edge("observe", "decide")
    graph.add_edge("decide", "act")
    graph.add_edge("act", "verify")

    def route_after_verify(state: AgentGraphState) -> str:
        if state.get("terminal_status") or state.get("goals_completed"):
            return "done"
        if state.get("step", 0) >= state.get("max_steps", 20):
            return "done"
        return "continue"

    graph.add_conditional_edges(
        "verify",
        route_after_verify,
        {"continue": "observe", "done": END},
    )
    return graph.compile()
