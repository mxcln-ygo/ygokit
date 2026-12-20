"""Policy boundary exposed by the YGOPro client."""
from typing import Mapping, Protocol, Any


class DecisionError(ValueError):
    """Malformed or unsupported decision request."""


class DecisionPolicy(Protocol):
    def decide(self, request: Mapping[str, Any]) -> dict[str, Any]: ...
