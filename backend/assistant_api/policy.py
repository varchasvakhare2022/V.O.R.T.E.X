from __future__ import annotations

from dataclasses import dataclass, field


BLOCKED_AUTOMATION_PATTERNS = (
    "send password",
    "send otp",
    "share otp",
    "share code",
    "transfer money",
    "pay ",
    "delete account",
    "delete file",
    "delete folder",
    "factory reset",
    "wipe drive",
    "format drive",
)

HIGH_RISK_AUTOMATION_PATTERNS = (
    "send message",
    "send email",
    "send whatsapp",
    "leave meeting",
    "delete email",
)


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    requires_confirmation: bool = False
    reasons: list[str] = field(default_factory=list)


class Phase1Policy:
    """Applies simple safety rules for desktop-agent actions."""

    def evaluate(self, *, query: str, tool_name: str, confirmed: bool = False) -> PolicyDecision:
        lowered = query.lower()

        blocked_reasons = [
            pattern
            for pattern in BLOCKED_AUTOMATION_PATTERNS
            if pattern in lowered
        ]
        if blocked_reasons:
            return PolicyDecision(
                allowed=False,
                reasons=[
                    "Blocked high-risk automation request.",
                    *[f"Matched blocked pattern: {reason}" for reason in blocked_reasons],
                ],
            )

        confirmation_reasons = [
            pattern
            for pattern in HIGH_RISK_AUTOMATION_PATTERNS
            if pattern in lowered
        ]
        if confirmation_reasons and not confirmed:
            return PolicyDecision(
                allowed=True,
                requires_confirmation=True,
                reasons=[
                    f"{tool_name} matched a high-risk action that should require confirmation.",
                    *[f"Matched pattern: {reason}" for reason in confirmation_reasons],
                ],
            )

        return PolicyDecision(
            allowed=True,
            requires_confirmation=False,
            reasons=[f"{tool_name} is allowed under the default Phase 1 policy."],
        )
