from __future__ import annotations

from assistant_api.policy import Phase1Policy, PolicyDecision


class PermissionManager:
    def __init__(self, policy: Phase1Policy | None = None) -> None:
        self.policy = policy or Phase1Policy()

    def evaluate(self, *, query: str, tool_name: str) -> PolicyDecision:
        return self.policy.evaluate(query=query, tool_name=tool_name)
