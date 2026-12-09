from __future__ import annotations

import re
import subprocess

from django.conf import settings

from ..policy import Phase1Policy
from .base import BaseTool, ToolResult


MEETING_URL_PATTERN = re.compile(
    r"(https?://[^\s]*(meet\.google\.com|zoom\.us|teams\.microsoft\.com)[^\s]*)",
    re.IGNORECASE,
)


class MeetingAgentTool(BaseTool):
    name = "meeting_agent"

    def __init__(self) -> None:
        self.policy = Phase1Policy()

    def run(self, query: str) -> ToolResult:
        if not getattr(settings, "VORTEX_MEETING_AGENT_ENABLED", True):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Meeting agent is disabled.",
                error="VORTEX_MEETING_AGENT_ENABLED is false.",
            )

        lowered = query.lower()
        url = self._extract_meeting_url(query)

        if url and any(token in lowered for token in ("join", "open", "launch", "start")):
            decision = self.policy.evaluate(query=query, tool_name=self.name)
            if decision.requires_confirmation:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="Joining a meeting should require confirmation.",
                    error="Confirmation required.",
                    data=[{"needs_confirmation": True, "url": url, "reasons": decision.reasons}],
                )
            if "meet.google.com" in url.lower() and "join" in lowered:
                return self._join_google_meet(url)
            return self._open_meeting_link(url)

        if url:
            if "meet.google.com" in url.lower():
                return self._join_google_meet(url)
            return self._open_meeting_link(url)

        if any(token in lowered for token in ("meeting summary", "summarize meeting", "draft follow-up", "meeting notes")):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Meeting summarization is scaffolded but needs transcript input.",
                error="Phase 1 currently prepares the meeting flow; transcript-driven summarization is the next step.",
            )

        return ToolResult(
            name=self.name,
            success=False,
            summary="No meeting-agent action was detected.",
            error="Supported Phase 1 meeting action is opening a meeting link with confirmation.",
        )

    def _extract_meeting_url(self, query: str) -> str | None:
        match = MEETING_URL_PATTERN.search(query)
        if match:
            return match.group(1)
        return None

    def _open_meeting_link(self, url: str) -> ToolResult:
        try:
            subprocess.Popen(
                ["cmd.exe", "/c", "start", "", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
            )
            return ToolResult(
                name=self.name,
                success=True,
                summary="Opened the meeting link in your browser.",
                data=[{"action": "open_meeting_link", "url": url, "send_enabled": False}],
                sources=[{"title": url, "url": url}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Failed to open the meeting link.",
                error=str(exc),
            )

    def _join_google_meet(self, url: str) -> ToolResult:
        script = rf"""
$url = '{url}'
Start-Process $url
Start-Sleep -Seconds 6
$wshell = New-Object -ComObject WScript.Shell
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class NativeMouse {{
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);
}}
"@
$targets = @('Google Meet', 'Meet', 'Chrome', 'Microsoft Edge')
$focused = $false
foreach ($target in $targets) {{
  if ($wshell.AppActivate($target)) {{
    $focused = $true
    break
  }}
}}
if (-not $focused) {{ exit 1 }}
Start-Sleep -Milliseconds 700
[System.Windows.Forms.SendKeys]::SendWait('{{ESC}}')
Start-Sleep -Milliseconds 300
[System.Windows.Forms.SendKeys]::SendWait('{{ESC}}')
Start-Sleep -Milliseconds 300
[System.Windows.Forms.SendKeys]::SendWait('{{TAB}}')
Start-Sleep -Milliseconds 180
[System.Windows.Forms.SendKeys]::SendWait('{{TAB}}')
Start-Sleep -Milliseconds 180
[System.Windows.Forms.SendKeys]::SendWait('{{TAB}}')
Start-Sleep -Milliseconds 180
[System.Windows.Forms.SendKeys]::SendWait('{{TAB}}')
Start-Sleep -Milliseconds 180
[System.Windows.Forms.SendKeys]::SendWait('{{ENTER}}')
Start-Sleep -Milliseconds 600
$screenWidth = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Width
$screenHeight = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Height
$joinX = [int]($screenWidth * 0.74)
$joinY = [int]($screenHeight * 0.53)
[NativeMouse]::SetCursorPos($joinX, $joinY) | Out-Null
Start-Sleep -Milliseconds 150
[NativeMouse]::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 120
[NativeMouse]::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)
"""
        try:
            result = subprocess.run(
                ["powershell.exe", "-Command", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                shell=False,
            )
            if result.returncode != 0:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="Opened the Google Meet link, but the join action did not complete.",
                    error="The Google Meet join automation returned a non-zero exit code.",
                    data=[{"action": "join_google_meet", "url": url, "join_attempted": False}],
                    sources=[{"title": url, "url": url}],
                )

            return ToolResult(
                name=self.name,
                success=True,
                summary="Opened the Google Meet link and attempted the primary join action.",
                data=[{"action": "join_google_meet", "url": url, "join_attempted": True}],
                sources=[{"title": url, "url": url}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Failed to automate the Google Meet join flow.",
                error=str(exc),
                data=[{"action": "join_google_meet", "url": url, "join_attempted": False}],
                sources=[{"title": url, "url": url}],
            )
