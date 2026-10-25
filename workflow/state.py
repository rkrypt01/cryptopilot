# The MVP passes a shared Python dictionary between sequential LangGraph nodes.
# This file documents the state shape for clarity and type checking.
from typing import TypedDict, Any, List


class CryptoPilotState(TypedDict, total=False):
    wallets: List[str]
    market: dict
    token_intelligence: dict
    risk: dict
    advice: dict
