"""
G-Cortex Central Orchestrator Agent Package.

Exports `session_manager` eagerly (lightweight stdlib) and loads `CentralOrchestrator` /
`central_orchestrator` lazily on first access so normal portal requests and serverless
cold starts never pay the ~1.7-3.5s Google ADK / GenAI import and initialization cost.
"""
from .session_manager import session_manager, Session, Message

__all__ = [
    "CentralOrchestrator",
    "central_orchestrator",
    "get_orchestrator",
    "session_manager",
    "Session",
    "Message",
]


def get_orchestrator():
    from .agent import get_orchestrator as _get
    return _get()


def __getattr__(name: str):
    if name == "CentralOrchestrator":
        from .agent import CentralOrchestrator
        return CentralOrchestrator
    if name == "central_orchestrator":
        return get_orchestrator()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
