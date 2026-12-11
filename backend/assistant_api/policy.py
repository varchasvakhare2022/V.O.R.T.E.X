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

PROTECTED_APP_AND_PATH_PATTERNS = (
    "1password",
    "bitwarden",
    "keepass",
    "dashlane",
    "lastpass",
    "credential manager",
    "regedit",
    "/.ssh/",
    "\\.ssh\\",
    "/.aws/",
    "\\.aws\\",
    "/.gnupg/",
    "id_rsa",
    ".env",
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
    """Applies safety guardrails and Roamies-style protected app/path blocklists for desktop actions."""

    def evaluate(self, *, query: str, tool_name: str, confirmed: bool = False) -> PolicyDecision:
        lowered = query.lower()

        protected_hits = [
            pattern
            for pattern in PROTECTED_APP_AND_PATH_PATTERNS
            if pattern in lowered
        ]
        if protected_hits:
            return PolicyDecision(
                allowed=False,
                reasons=[
                    "Protected app or sensitive secret path is off-limits.",
                    *[f"Matched hands-off resource: {hit}" for hit in protected_hits],
                ],
            )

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
        if "whatsapp" in lowered and any(tok in lowered for tok in ("send ", "reply ")):
            if "send whatsapp" not in confirmation_reasons:
                confirmation_reasons.append("send whatsapp message")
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
