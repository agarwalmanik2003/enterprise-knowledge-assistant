"""Build the same workflow for in-memory and PostgreSQL execution."""

from langgraph.graph import END, START, StateGraph

from . import routing
from .feedback import collect_clarification, collect_feedback
from .nodes import Nodes, initialize_question
from .state import AgentState


def build_graph(saver, nodes: Nodes):
    graph = StateGraph(AgentState)
    graph.add_node("initialize_question", initialize_question)
    graph.add_edge(START, "initialize_question")
    graph.add_edge("initialize_question", "direct_rag")
    searches = ["direct_rag", "corrective_rag", "advanced_rag"]
    for name in searches:
        graph.add_node(name, nodes.fetch)
        graph.add_edge(name, "generate_grounded_answer")
    graph.add_node("generate_grounded_answer", nodes.generate)
    graph.add_node("collect_feedback", collect_feedback)
    graph.add_node("rewrite_query", nodes.plan)
    graph.add_node("collect_clarification", collect_clarification)
    graph.add_node("evaluate_fallback", lambda s: {"workflow_status": "evaluating_fallback"})
    graph.add_node("general_ai_fallback", nodes.general)
    graph.add_node("resolve_question", lambda s: {"workflow_status": "resolved"})
    graph.add_node("escalate_to_human", nodes.escalate)
    graph.add_conditional_edges("generate_grounded_answer", routing.after_generation,
                                ["collect_clarification", "collect_feedback"])
    graph.add_conditional_edges("collect_feedback", routing.after_feedback,
                                ["resolve_question", "rewrite_query", "evaluate_fallback", "escalate_to_human"])
    graph.add_conditional_edges("rewrite_query", routing.after_plan,
                                ["corrective_rag", "advanced_rag", "collect_clarification"])
    graph.add_conditional_edges("collect_clarification", routing.after_clarification,
                                searches + ["escalate_to_human"])
    graph.add_conditional_edges("evaluate_fallback", routing.fallback_route,
                                ["general_ai_fallback", "escalate_to_human"])
    graph.add_conditional_edges("general_ai_fallback", lambda s: "collect_feedback"
                                if s["fallback_used"] else "escalate_to_human",
                                ["collect_feedback", "escalate_to_human"])
    for name in ("resolve_question", "escalate_to_human"):
        graph.add_edge(name, END)
    return graph.compile(checkpointer=saver)
