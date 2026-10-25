from langgraph.graph import StateGraph, START, END
from workflow.state import CryptoPilotState
from agents.market_intelligence import run_market_intelligence
from agents.token_intelligence import run_token_intelligence
from agents.portfolio_risk import run_portfolio_risk
from agents.portfolio_advisor import run_portfolio_advisor


def build_graph():
    graph = StateGraph(CryptoPilotState)
    graph.add_node("market_intelligence", run_market_intelligence)
    graph.add_node("token_intelligence", run_token_intelligence)
    graph.add_node("portfolio_risk", run_portfolio_risk)
    graph.add_node("portfolio_advisor", run_portfolio_advisor)

    # Explicit sequential execution; no parallel branches.
    graph.add_edge(START, "market_intelligence")
    graph.add_edge("market_intelligence", "token_intelligence")
    graph.add_edge("token_intelligence", "portfolio_risk")
    graph.add_edge("portfolio_risk", "portfolio_advisor")
    graph.add_edge("portfolio_advisor", END)
    return graph.compile()


workflow = build_graph()


def run_workflow(initial_state):
    return workflow.invoke(initial_state)
