from __future__ import annotations

import re
import subprocess

from django.conf import settings

from ..policy import Phase1Policy
from .base import BaseTool, ToolResult
from .desktop_app_control import APP_CATALOG


class DesktopInputControlTool(BaseTool):
    name = "desktop_input_control"

    def __init__(self) -> None:
        self.policy = Phase1Policy()

    def run(self, query: str) -> ToolResult:
        if not getattr(settings, "VORTEX_DESKTOP_INPUT_ENABLED", True):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Desktop input control is disabled.",
                error="VORTEX_DESKTOP_INPUT_ENABLED is false.",
            )

        policy = self.policy.evaluate(query=query, tool_name=self.name)
        if not policy.allowed:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Desktop input action was blocked by policy.",
                error="; ".join(policy.reasons),
            )
        if policy.requires_confirmation:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Desktop input action requires confirmation.",
                error="Confirmation required before typing or sending content.",
                data=[{"needs_confirmation": True, "reasons": policy.reasons}],
            )

        lowered = query.lower()
        if "clipboard" in lowered or "copy " in lowered:
            text = self._extract_payload(query, ("copy to clipboard", "copy this to clipboard", "clipboard", "copy"))
            if not text:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="No clipboard text was detected.",
                    error="The request did not include any text to copy.",
                )
            return self._copy_to_clipboard(text)

        if "paste" in lowered:
            return self._paste_clipboard()

        if "backspace" in lowered:
            return self._send_keys("{BACKSPACE}", "backspace")

        if any(token in lowered for token in ("remove ", "delete ")):
            edit_result = self._handle_edit_request(query)
            if edit_result is not None:
                return edit_result

        if "type " in lowered or "write " in lowered:
            text, target_app = self._extract_typing_request(query)
            if not text:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="No typing payload was detected.",
                    error="The request did not include any text to type.",
                )
            return self._type_text(text, target_app)

        return ToolResult(
            name=self.name,
            success=False,
            summary="No desktop input action was detected.",
            error="Supported Phase 1 actions are copy to clipboard, paste, and type text.",
        )

    def _extract_payload(self, query: str, prefixes: tuple[str, ...]) -> str:
        lowered = query.lower()
        for prefix in prefixes:
            index = lowered.find(prefix)
            if index == -1:
                continue
            payload = query[index + len(prefix):].strip(" :,-")
            if payload:
                return payload
        return ""

    def _extract_typing_request(self, query: str) -> tuple[str, str | None]:
        quoted_match = re.search(
            r"(?:type|write)\s+[\"“'](?P<text>.+?)[\"”'](?:\s+(?:in|into|on)\s+(?P<target>.+))?$",
            query,
            re.IGNORECASE,
        )
        if quoted_match:
            return (
                quoted_match.group("text").strip(),
                self._detect_target_app((quoted_match.group("target") or "").strip()),
            )

        payload = self._extract_payload(query, ("type", "write"))
        target_app = None
        target_match = re.search(r"\s+(?:in|into|on)\s+(.+)$", payload, re.IGNORECASE)
        if target_match:
            target_app = self._detect_target_app(target_match.group(1).strip())
            payload = payload[: target_match.start()].strip()

        return payload.strip("\"' "), target_app

    def _handle_edit_request(self, query: str) -> ToolResult | None:
        lowered = query.lower()
        if any(token in lowered for token in ("from start", "from starting", "from beginning", "at start", "at beginning")):
            return self._send_keys("^{HOME}{DELETE}", "delete_from_start")
        if any(token in lowered for token in ("last character", "from end", "at end")):
            return self._send_keys("^{END}{BACKSPACE}", "delete_from_end")
        return None

    def _detect_target_app(self, text: str) -> str | None:
        lowered = text.lower()
        for app_key, config in APP_CATALOG.items():
            for alias in config.get("aliases", []):
                if re.search(rf"\b{re.escape(alias)}\b", lowered):
                    return app_key
        return None

    def _copy_to_clipboard(self, text: str) -> ToolResult:
        try:
            result = subprocess.run(
                ["powershell.exe", "-Command", f'Set-Clipboard -Value @\"\n{text}\n\"@'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                shell=False,
            )
            if result.returncode != 0:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="Failed to copy text to the clipboard.",
                    error="The clipboard command returned a non-zero exit code.",
                )
            return ToolResult(
                name=self.name,
                success=True,
                summary="Copied text to the clipboard.",
                data=[{"action": "copy_to_clipboard", "text": text}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Failed to copy text to the clipboard.",
                error=str(exc),
            )

    def _paste_clipboard(self) -> ToolResult:
        try:
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-Command",
                    '$wshell = New-Object -ComObject WScript.Shell; $wshell.SendKeys("^v")',
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                shell=False,
            )
            if result.returncode != 0:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="Failed to paste clipboard contents.",
                    error="The paste command returned a non-zero exit code.",
                )
            return ToolResult(
                name=self.name,
                success=True,
                summary="Triggered clipboard paste in the active window.",
                data=[{"action": "paste_clipboard"}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Failed to paste clipboard contents.",
                error=str(exc),
            )

    def _type_text(self, text: str, target_app: str | None) -> ToolResult:
        script_parts = [
            f'Set-Clipboard -Value @"\n{text}\n"@',
            "Add-Type -AssemblyName System.Windows.Forms",
            "$wshell = New-Object -ComObject WScript.Shell",
        ]
        if target_app:
            candidates = list(APP_CATALOG[target_app].get("focus_titles", [])) + list(APP_CATALOG[target_app].get("aliases", []))
            powershell_candidates = ", ".join(f"'{candidate}'" for candidate in candidates)
            script_parts.extend(
                [
                    f"$targets = @({powershell_candidates})",
                    "$focused = $false",
                    "foreach ($target in $targets) { if ($wshell.AppActivate($target)) { $focused = $true; break } }",
                    "if (-not $focused) { exit 1 }",
                    "Start-Sleep -Milliseconds 500",
                ]
            )
        script_parts.append('[System.Windows.Forms.SendKeys]::SendWait("^v")')
        script = "; ".join(script_parts)

        try:
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-Command",
                    script,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                shell=False,
            )
            if result.returncode != 0:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="Failed to type text into the active window.",
                    error="The typing command returned a non-zero exit code. The target window may not have been focused.",
                )
            return ToolResult(
                name=self.name,
                success=True,
                summary="Typed text into the active window.",
                data=[{"action": "type_text", "text": text, "target_app": target_app}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Failed to type text into the active window.",
                error=str(exc),
            )

    def _send_keys(self, keys: str, action: str) -> ToolResult:
        try:
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-Command",
                    (
                        "Add-Type -AssemblyName System.Windows.Forms; "
                        f'[System.Windows.Forms.SendKeys]::SendWait("{keys}")'
                    ),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                shell=False,
            )
            if result.returncode != 0:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="Failed to edit text in the active window.",
                    error="The edit command returned a non-zero exit code.",
                )
            return ToolResult(
                name=self.name,
                success=True,
                summary="Edited text in the active window.",
                data=[{"action": action}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Failed to edit text in the active window.",
                error=str(exc),
            )
