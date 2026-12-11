from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import re
import subprocess
import time

from django.conf import settings

from ..policy import Phase1Policy
from .base import BaseTool, ToolResult
from .desktop_app_control import APP_CATALOG, bring_window_to_front, find_matching_window


VAGUE_CLICK_PRONOUNS = {
    "it",
    "this",
    "that",
    "them",
    "those",
    "these",
    "there",
    "here",
    "one",
    "something",
    "anything",
}

CAPTION_CHROME_TERMS = (
    "appwindow custom title bar",
    "title bar",
    "titlebar",
    "close",
    "minimize",
    "minimise",
    "maximize",
    "maximise",
    "restore",
    "chrome legacy window",
)


def _ensure_dpi_aware() -> None:
    """Keep SetCursorPos in the same physical pixel coordinate space as UIA & screenshots."""
    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        else:
            user32.SetProcessDPIAware()
    except Exception:
        pass


# Win32 SendInput constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000

WHEEL_DELTA = 120

VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "page up": 0x21,
    "pagedown": 0x22,
    "page down": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "del": 0x2E,
    "delete": 0x2E,
    "win": 0x5B,
    "windows": 0x5B,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "+": 0xBB,
    "=": 0xBB,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
}
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK_MAP[_c] = ord(_c.upper())


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _send_inputs(items: list[_INPUT]) -> None:
    arr = (_INPUT * len(items))(*items)
    ctypes.windll.user32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))


def _vk_down(vk: int) -> _INPUT:
    return _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=None)))


def _vk_up(vk: int) -> _INPUT:
    return _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=None)))


def send_hotkey(*keys: str) -> None:
    codes = [VK_MAP[k.lower()] for k in keys if k.lower() in VK_MAP]
    if not codes:
        return
    seq = [_vk_down(vk) for vk in codes] + [_vk_up(vk) for vk in reversed(codes)]
    _send_inputs(seq)


def set_clipboard_text(text: str) -> bool:
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

    data = text.encode("utf-16-le") + b"\x00\x00"
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(h_mem)
        user32.SetClipboardData(CF_UNICODETEXT, h_mem)
        return True
    finally:
        user32.CloseClipboard()


def send_unicode_text(text: str) -> None:
    if "\n" in text or len(text) > 55 or any(ord(ch) > 0xFFFF for ch in text):
        if set_clipboard_text(text):
            time.sleep(0.05)
            send_hotkey("ctrl", "v")
            return

    events: list[_INPUT] = []
    for ch in text:
        code = ord(ch)
        if ch == "\n":
            events.append(_vk_down(VK_MAP["enter"]))
            events.append(_vk_up(VK_MAP["enter"]))
            continue
        events.append(_INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=None))))
        events.append(_INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=None))))
    if events:
        _send_inputs(events)


def focus_window_by_title(substrings: list[str]) -> bool:
    user32 = ctypes.windll.user32
    matched_hwnd = None

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd, _lparam):
        nonlocal matched_hwnd
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title_lower = buf.value.lower()
        for sub in substrings:
            if sub.lower() in title_lower:
                matched_hwnd = hwnd
                return False
        return True

    user32.EnumWindows(enum_cb, 0)
    if not matched_hwnd:
        return False

    SW_RESTORE = 9
    if user32.IsIconic(matched_hwnd):
        user32.ShowWindow(matched_hwnd, SW_RESTORE)
    user32.SetForegroundWindow(matched_hwnd)
    return True


NAMED_SHORTCUTS: list[tuple[tuple[str, ...], list[str], str, str]] = [
    (("select all",), ["ctrl", "a"], "select_all", "Selected all."),
    (("copy that", "copy selection", "ctrl+c"), ["ctrl", "c"], "copy_selection", "Copied selection."),
    (("cut that", "cut selection", "ctrl+x"), ["ctrl", "x"], "cut_selection", "Cut selection."),
    (("undo", "ctrl+z"), ["ctrl", "z"], "undo", "Undid the last action."),
    (("redo", "ctrl+y"), ["ctrl", "y"], "redo", "Redid the last action."),
    (("save file", "save this", "ctrl+s", "press save"), ["ctrl", "s"], "save", "Triggered Save (Ctrl+S)."),
    (("new tab", "open new tab", "open a tab"), ["ctrl", "t"], "new_tab", "Opened a new browser tab."),
    (("close tab", "close this tab", "close current tab"), ["ctrl", "w"], "close_tab", "Closed the active tab."),
    (("reopen tab", "reopen closed tab", "undo close tab"), ["ctrl", "shift", "t"], "reopen_tab", "Reopened closed tab."),
    (("next tab", "switch tab"), ["ctrl", "tab"], "next_tab", "Switched to next tab."),
    (("previous tab", "prev tab"), ["ctrl", "shift", "tab"], "prev_tab", "Switched to previous tab."),
    (("refresh page", "reload page", "refresh browser"), ["ctrl", "r"], "refresh", "Refreshed the active page."),
    (("go back", "navigate back", "browser back"), ["alt", "left"], "go_back", "Navigated back."),
    (("go forward", "navigate forward"), ["alt", "right"], "go_forward", "Navigated forward."),
    (("switch window", "alt tab", "alt+tab", "previous app"), ["alt", "tab"], "alt_tab", "Switched window."),
    (("close window", "alt f4", "alt+f4"), ["alt", "f4"], "alt_f4", "Closed the active window."),
    (("zoom in",), ["ctrl", "+"], "zoom_in", "Zoomed in."),
    (("zoom out",), ["ctrl", "-"], "zoom_out", "Zoomed out."),
    (("find on page", "ctrl+f"), ["ctrl", "f"], "find", "Opened Find (Ctrl+F)."),
    (("delete word", "delete last word", "remove last word"), ["ctrl", "backspace"], "delete_word", "Deleted last word."),
]


class DesktopInputControlTool(BaseTool):
    name = "desktop_input_control"

    def __init__(self) -> None:
        self.policy = Phase1Policy()

    def run(self, query: str, *, llm_generate_fn=None) -> ToolResult:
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

        lowered = query.lower().strip()

        # 0. Dedicated WhatsApp chat opening / sending automation (avoids blind clicking titlebars)
        if "whatsapp" in lowered and (
            any(tok in lowered for tok in ("chat", "send", "message", "reply", "text "))
            or re.search(r"\bopen\s+.+\s+on\s+whatsapp\b", lowered)
        ):
            return self._handle_whatsapp_action(query)

        # 1. Mouse move
        move_match = re.search(r"move\s+(?:the\s+)?mouse\s+(?:to|at)\s+(\d{1,5})[\s,x]+(\d{1,5})", lowered)
        if move_match:
            _ensure_dpi_aware()
            x, y = int(move_match.group(1)), int(move_match.group(2))
            ctypes.windll.user32.SetCursorPos(x, y)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Moved mouse cursor to ({x}, {y}).",
                data=[{"action": "mouse_move", "x": x, "y": y}],
            )

        # 2. Mouse clicks (coordinates, named UI element, or in-place)
        if re.search(r"\b(?:double[\s-]?click|right[\s-]?click|middle[\s-]?click|left[\s-]?click|click)\b", lowered):
            return self._handle_click(query, lowered, llm_generate_fn=llm_generate_fn)

        # 3. Scrolling
        scroll_match = re.search(r"\bscroll\s+(down|up|left|right)(?:\s+(\d+))?\b", lowered)
        if scroll_match or lowered in {"scroll down", "scroll up"}:
            direction = scroll_match.group(1) if scroll_match else ("up" if "up" in lowered else "down")
            steps = int(scroll_match.group(2)) if (scroll_match and scroll_match.group(2)) else 4
            return self._handle_scroll(direction, steps)

        # 4. Clear all / delete line / edit
        if any(tok in lowered for tok in ("clear all", "select all and delete")):
            send_hotkey("ctrl", "a")
            time.sleep(0.04)
            send_hotkey("delete")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Cleared text in the active control.",
                data=[{"action": "clear_all"}],
            )

        if any(tok in lowered for tok in ("delete line", "delete this line", "remove line")):
            send_hotkey("home")
            time.sleep(0.03)
            send_hotkey("shift", "end")
            time.sleep(0.03)
            send_hotkey("backspace")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Deleted current line.",
                data=[{"action": "delete_line"}],
            )

        # 5. Copy to clipboard explicit payload (e.g. "copy hello to clipboard" or "copy to clipboard hello")
        if "clipboard" in lowered or re.match(r"^\s*copy\s+.+", lowered):
            if lowered in {"copy", "copy that", "copy selection"}:
                send_hotkey("ctrl", "c")
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary="Copied selection.",
                    data=[{"action": "copy_selection"}],
                )
            text = self._extract_payload(query, ("copy to clipboard", "copy this to clipboard", "clipboard", "copy"))
            if text:
                ok = set_clipboard_text(text)
                return ToolResult(
                    name=self.name,
                    success=ok,
                    summary="Copied text to clipboard." if ok else "Could not open Windows clipboard.",
                    data=[{"action": "copy_to_clipboard", "text": text}],
                )

        if "paste" in lowered:
            send_hotkey("ctrl", "v")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Pasted clipboard contents into the active window.",
                data=[{"action": "paste_clipboard"}],
            )

        # 6. Type / write text (supports "type hello and press enter")
        if re.search(r"\b(?:type|write)\b", lowered):
            return self._handle_type_command(query)

        # 7. Named keyboard shortcuts & hotkeys
        for phrases, combo, action_id, summary in NAMED_SHORTCUTS:
            if any(phrase in lowered for phrase in phrases):
                send_hotkey(*combo)
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=summary,
                    data=[{"action": action_id, "keys": combo}],
                )

        # 8. "press <key or combo>" / "hit <key>"
        press_match = re.search(r"\b(?:press|hit|tap|hotkey|shortcut)\s+([a-z0-9+\-\s.]+)$", lowered)
        if press_match:
            combo = [part.strip() for part in re.split(r"[\s+]+", press_match.group(1).strip()) if part.strip()]
            valid = [k for k in combo if k in VK_MAP]
            if valid:
                send_hotkey(*valid)
                pretty = "+".join(k.upper() for k in valid)
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=f"Pressed {pretty}.",
                    data=[{"action": "key_press", "keys": valid}],
                )

        if "backspace" in lowered:
            send_hotkey("backspace")
            return ToolResult(name=self.name, success=True, summary="Pressed Backspace.", data=[{"action": "backspace"}])

        if any(token in lowered for token in ("remove ", "delete ")):
            edit_result = self._handle_edit_request(query)
            if edit_result is not None:
                return edit_result

        # 9. Active open messaging chat send ("Send him a funny emoji", "send hi", "reply ok")
        active_send_res = self._maybe_handle_active_messaging_send(query)
        if active_send_res is not None:
            return active_send_res

        if llm_generate_fn is not None or re.search(
            r"\b(?:open|select|choose|tap|hit|check|click|send|reply|chat|message|thread|first|1st|second|2nd|third|3rd|top|unread|teach|where\s+do\s+i)\b",
            lowered,
        ):
            return self._run_adaptive_fallback(query, llm_generate_fn=llm_generate_fn)

        return ToolResult(
            name=self.name,
            success=False,
            summary="No desktop input action was matched.",
            error="Supported input actions: click (at coords or button label), double/right click, scroll, type/write text, copy/paste, and keyboard shortcuts.",
        )

    def _run_adaptive_fallback(self, query: str, *, llm_generate_fn=None) -> ToolResult:
        from ..adaptive_screen_agent import AdaptiveScreenAgent

        res = AdaptiveScreenAgent().try_autonomous_resolve(goal=query, llm_generate_fn=llm_generate_fn)
        if res.get("status") == "done":
            return ToolResult(
                name=self.name,
                success=True,
                summary=res.get("summary") or "Completed screen task using adaptive vision.",
                data=[{"action": "adaptive_ui", "steps": res.get("steps") or []}],
            )
        teach = res.get("teach_pending") or {}
        return ToolResult(
            name=self.name,
            success=False,
            summary=res.get("summary") or "Show me where to click or how to do this task.",
            data=[{"needs_learning": True, "teach_pending": teach, "annotations": teach.get("annotations") or []}],
        )

    def _handle_click(self, query: str, lowered: str, *, llm_generate_fn=None) -> ToolResult:
        _ensure_dpi_aware()
        click_type = "double" if re.search(r"\bdouble[\s-]?click\b", lowered) else (
            "right" if re.search(r"\bright[\s-]?click\b", lowered) else (
                "middle" if re.search(r"\bmiddle[\s-]?click\b", lowered) else "left"
            )
        )

        # Coordinate click: "click 500 300" / "click at 500, 300"
        coord = re.search(r"(?:at\s+)?(\d{1,5})[\s,x]+(\d{1,5})\b", lowered)
        if coord:
            x, y = int(coord.group(1)), int(coord.group(2))
            ctypes.windll.user32.SetCursorPos(x, y)
            time.sleep(0.03)
            self._mouse_click_here(click_type)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Performed {click_type} click at ({x}, {y}).",
                data=[{"action": "click", "click_type": click_type, "x": x, "y": y}],
            )

        # Extract named button/element label if provided
        label_match = re.search(
            r"(?:double[\s-]?click|right[\s-]?click|middle[\s-]?click|left[\s-]?click|click)\s+(?:on\s+|the\s+|button\s+)?[\"“']?(?P<target>.+?)[\"”']?$",
            query,
            re.IGNORECASE,
        )
        raw_target = (label_match.group("target").strip(" .,!?\"'") if label_match else "")
        target = re.sub(r"\b(?:button|link|icon|menu|please|here|now)\b", "", raw_target, flags=re.IGNORECASE).strip()

        if raw_target and (target.lower() in VAGUE_CLICK_PRONOUNS or raw_target.lower() in VAGUE_CLICK_PRONOUNS):
            if llm_generate_fn is not None:
                return self._run_adaptive_fallback(query, llm_generate_fn=llm_generate_fn)
            return ToolResult(
                name=self.name,
                success=False,
                summary="Please tell me the exact button, chat, or text to click (for example, 'click Search' or 'click Rahul').",
                error="Ambiguous pronoun target ignored to avoid clicking the wrong control or window close button.",
            )

        if not target:
            self._mouse_click_here(click_type)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Performed {click_type} click at current cursor position.",
                data=[{"action": "click", "click_type": click_type}],
            )

        found = self._find_uia_element_center(target)
        click_source = "uia"
        if found is None:
            found = self._find_ocr_target_center(target)
            click_source = "ocr"
        if found is None:
            if llm_generate_fn is not None:
                return self._run_adaptive_fallback(query, llm_generate_fn=llm_generate_fn)
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Could not find UI control '{target}' on screen.",
                error=f"No clickable UI element or visible label matching '{target}' was found on screen.",
            )

        cx, cy, el_name = found
        ctypes.windll.user32.SetCursorPos(cx, cy)
        time.sleep(0.04)
        self._mouse_click_here(click_type)
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Clicked '{el_name}' at ({cx}, {cy}).",
            data=[{"action": "click_element", "click_type": click_type, "target": el_name, "x": cx, "y": cy, "via": click_source}],
        )

    def _mouse_click_here(self, click_type: str) -> None:
        if click_type == "right":
            down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
            count = 1
        elif click_type == "middle":
            down, up = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
            count = 1
        elif click_type == "double":
            down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
            count = 2
        else:
            down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
            count = 1

        for idx in range(count):
            _send_inputs(
                [
                    _INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=down, time=0, dwExtraInfo=None))),
                    _INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=up, time=0, dwExtraInfo=None))),
                ]
            )
            if idx + 1 < count:
                time.sleep(0.06)

    def _find_uia_element_center(self, target: str) -> tuple[int, int, str] | None:
        clean_target = (target or "").strip().lower()
        if not clean_target or clean_target in VAGUE_CLICK_PRONOUNS:
            return None
        allow_chrome = any(tok in clean_target for tok in ("close", "minimize", "minimise", "maximize", "maximise", "restore", "title bar", "titlebar"))
        safe_target = target.replace("'", "''")
        allow_chrome_ps = "$true" if allow_chrome else "$false"
        ps_script = rf"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$code = @'
using System;
using System.Runtime.InteropServices;
public class WinFg {{
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}}
'@
Add-Type -TypeDefinition $code -ErrorAction SilentlyContinue
[WinFg]::SetProcessDPIAware() | Out-Null
$fg = [WinFg]::GetForegroundWindow()
$fgTop = 0.0
$roots = @()
if ($fg -ne [System.IntPtr]::Zero) {{
  try {{
    $fgEl = [System.Windows.Automation.AutomationElement]::FromHandle($fg)
    if ($fgEl) {{
      $roots += $fgEl
      $fgTop = $fgEl.Current.BoundingRectangle.Top
    }}
  }} catch {{}}
}}
if ($roots.Count -eq 0) {{ $roots += [System.Windows.Automation.AutomationElement]::RootElement }}
$needle = '{safe_target}'.ToLower().Trim()
$allowChrome = {allow_chrome_ps}
$bestScore = 0
$bestMatch = $null
foreach ($root in $roots) {{
  if (-not $root) {{ continue }}
  $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  $count = [Math]::Min($all.Count, 600)
  for ($i = 0; $i -lt $count; $i++) {{
    $el = $all.Item($i)
    $name = $el.Current.Name
    if ([string]::IsNullOrWhiteSpace($name)) {{ continue }}
    $nlow = $name.ToLower().Trim()
    $r = $el.Current.BoundingRectangle
    if ($r.Width -le 4 -or $r.Height -le 4 -or [double]::IsInfinity($r.Left) -or [double]::IsInfinity($r.Top)) {{ continue }}
    $cx = [int]($r.Left + $r.Width / 2)
    $cy = [int]($r.Top + $r.Height / 2)
    if ($cx -lt 0 -or $cy -lt 0) {{ continue }}

    if (-not $allowChrome) {{
      if ($nlow -match 'title\s*bar|appwindow|chrome legacy window|^close$|^minimize$|^minimise$|^maximize$|^maximise$|^restore$|^system$') {{ continue }}
      if ($fg -ne [System.IntPtr]::Zero -and -not [double]::IsInfinity($fgTop) -and $cy -le ($fgTop + 36)) {{ continue }}
    }}

    $score = 0
    if ($nlow -eq $needle) {{ $score = 100 }}
    elseif ($nlow -match ('\b' + [regex]::Escape($needle) + '\b')) {{ $score = 75 }}
    elseif ($needle.Length -ge 3 -and $nlow.Contains($needle)) {{ $score = 45 }}

    if ($score -gt $bestScore) {{
      $bestScore = $score
      $bestMatch = @{{ name = $name; x = $cx; y = $cy }}
      if ($bestScore -ge 100) {{ break }}
    }}
  }}
  if ($bestScore -ge 100) {{ break }}
}}
if ($bestMatch) {{ $bestMatch | ConvertTo-Json -Compress }}
"""
        try:
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            out = (res.stdout or "").strip()
            if not out:
                return None
            data = json.loads(out)
            cx, cy, name = int(data["x"]), int(data["y"]), str(data["name"])
            if not allow_chrome and any(term in name.lower() for term in CAPTION_CHROME_TERMS):
                return None
            return cx, cy, name
        except Exception:
            return None

    def _find_ocr_target_center(self, target: str) -> tuple[int, int, str] | None:
        from pathlib import Path
        import tempfile
        from PIL import ImageGrab
        from .screen_observer import run_windows_ocr

        if (target or "").strip().lower() in VAGUE_CLICK_PRONOUNS:
            return None
        tokens = [t.lower() for t in target.split() if t.strip()]
        if not tokens:
            return None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                shot_path = Path(tmp) / "click_ocr.png"
                ImageGrab.grab(all_screens=True).save(shot_path)
                ocr = run_windows_ocr(shot_path, include_words=True)
        except Exception:
            return None

        words = ocr.get("words") or []
        if not words:
            return None

        # First look for contiguous phrase sequence match, then substring single-word match
        n = len(tokens)
        if n > 1:
            for idx in range(len(words) - n + 1):
                seq = words[idx : idx + n]
                if all(tokens[k] in str(seq[k].get("text") or "").lower() for k in range(n)):
                    xs = [int(w["x"]) for w in seq]
                    x2s = [int(w["x"]) + int(w["w"]) for w in seq]
                    ys = [int(w["y"]) for w in seq]
                    y2s = [int(w["y"]) + int(w["h"]) for w in seq]
                    cx = int((min(xs) + max(x2s)) / 2)
                    cy = int((min(ys) + max(y2s)) / 2)
                    label = " ".join(str(w.get("text") or "") for w in seq)
                    return cx, cy, label

        needle = " ".join(tokens)
        for w in words:
            text = str(w.get("text") or "")
            if needle in text.lower() or tokens[0] == text.lower().strip(".,:!?"):
                cx = int(w["x"]) + int(w["w"]) // 2
                cy = int(w["y"]) + int(w["h"]) // 2
                return cx, cy, text
        return None

    def _handle_scroll(self, direction: str, steps: int) -> ToolResult:
        amount = max(1, min(20, steps)) * WHEEL_DELTA
        if direction == "down":
            flag, delta = MOUSEEVENTF_WHEEL, -amount
        elif direction == "up":
            flag, delta = MOUSEEVENTF_WHEEL, amount
        elif direction == "right":
            flag, delta = MOUSEEVENTF_HWHEEL, amount
        else:
            flag, delta = MOUSEEVENTF_HWHEEL, -amount

        _send_inputs(
            [
                _INPUT(
                    type=INPUT_MOUSE,
                    union=_INPUT_UNION(
                        mi=_MOUSEINPUT(dx=0, dy=0, mouseData=delta & 0xFFFFFFFF, dwFlags=flag, time=0, dwExtraInfo=None)
                    ),
                )
            ]
        )
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Scrolled {direction}.",
            data=[{"action": "scroll", "direction": direction, "steps": steps}],
        )

    def _handle_type_command(self, query: str) -> ToolResult:
        hit_enter = False
        cleaned = query.strip()
        if re.search(r"\s+(?:and|then)\s+(?:press|hit)\s+enter\s*$", cleaned, re.IGNORECASE):
            hit_enter = True
            cleaned = re.sub(r"\s+(?:and|then)\s+(?:press|hit)\s+enter\s*$", "", cleaned, flags=re.IGNORECASE).strip()

        text, target_app = self._extract_typing_request(cleaned)
        if not text:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No typing payload was detected.",
                error="Tell me what text you want me to type.",
            )

        if target_app:
            candidates = list(APP_CATALOG[target_app].get("focus_titles", [])) + list(APP_CATALOG[target_app].get("aliases", []))
            if not focus_window_by_title(candidates):
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary=f"Could not focus {target_app} before typing.",
                    error=f"{target_app} window was not found.",
                )
            time.sleep(0.18)

        send_unicode_text(text)
        if hit_enter:
            time.sleep(0.06)
            send_hotkey("enter")

        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Typed text into {target_app or 'the active window'}.",
            data=[{"action": "type_text", "text": text, "target_app": target_app, "pressed_enter": hit_enter}],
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
                quoted_match.group("text"),
                self._detect_target_app((quoted_match.group("target") or "").strip()),
            )

        payload = self._extract_payload(query, ("type", "write"))
        target_app = None
        target_match = re.search(r"\s+(?:in|into|on)\s+(.+)$", payload, re.IGNORECASE)
        if target_match:
            maybe_app = self._detect_target_app(target_match.group(1).strip())
            if maybe_app:
                target_app = maybe_app
                payload = payload[: target_match.start()].strip()

        return payload.strip("\"' "), target_app

    def _handle_edit_request(self, query: str) -> ToolResult | None:
        lowered = query.lower()
        if any(token in lowered for token in ("from start", "from starting", "from beginning", "at start", "at beginning")):
            send_hotkey("ctrl", "home")
            time.sleep(0.03)
            send_hotkey("delete")
            return ToolResult(name=self.name, success=True, summary="Deleted character at start.", data=[{"action": "delete_from_start"}])
        if any(token in lowered for token in ("last character", "from end", "at end")):
            send_hotkey("ctrl", "end")
            time.sleep(0.03)
            send_hotkey("backspace")
            return ToolResult(name=self.name, success=True, summary="Deleted last character.", data=[{"action": "delete_from_end"}])
        return None

    @staticmethod
    def _extract_whatsapp_intent(query: str) -> tuple[str, str]:
        """Extract (contact, message_text) cleanly from natural WhatsApp chat/send commands."""
        raw = " ".join((query or "").strip().split())
        contact = ""
        msg_text = ""

        # Split optional message clause: "... and send <msg>" / "send message <msg> to <contact>" / "send <msg> to <contact>"
        send_match = re.search(
            r"(?:\s+(?:and|then)\s+|\s+|^)(?:send|reply)\s+(?:(?:a|the)\s+)?(?:whatsapp\s+|person\s+|personal\s+)?messages?\s*(?:to\s+(?P<to_target>[^:]+?))?(?:\s*[:\-]\s*|\s+(?:that|saying)\s+)?(?P<msg1>.+)?$",
            raw,
            re.IGNORECASE,
        )
        if send_match:
            head = raw[: send_match.start()].strip(" ,.")
            to_target = (send_match.group("to_target") or "").strip(" ,.'\"")
            cand_msg = (send_match.group("msg1") or "").strip(" ,.'\"")
            if cand_msg:
                trailing_to = re.search(r"^(?P<body>.+?)\s+to\s+(?P<who>.+?)(?:\s+on\s+whatsapp)?$", cand_msg, re.IGNORECASE)
                if trailing_to and not to_target:
                    cand_msg = trailing_to.group("body").strip(" ,.'\"")
                    to_target = trailing_to.group("who").strip(" ,.'\"")
                if not re.match(r"^(?:to\s+.+|message|messages|a\s+message|him|her|them|it)$", cand_msg, re.IGNORECASE):
                    msg_text = cand_msg
            if to_target and not contact:
                cleaned_to = re.sub(r"\s+on\s+whatsapp$", "", to_target, flags=re.IGNORECASE).strip(" ,.'\"")
                if cleaned_to.lower() not in {"whatsapp", "chat", "person", "someone"}:
                    contact = cleaned_to
        else:
            simpler_send = re.search(
                r"\s+(?:and|then)\s+send\s+(?P<msg2>.+)$",
                raw,
                re.IGNORECASE,
            )
            if simpler_send:
                head = raw[: simpler_send.start()].strip(" ,.")
                cand = (simpler_send.group("msg2") or "").strip(" ,.'\"")
                if cand and not re.match(r"^(?:a\s+)?(?:person\s+|personal\s+)?messages?$", cand, re.IGNORECASE):
                    msg_text = cand
            else:
                direct_send_to = re.match(
                    r"^(?:please\s+|can you\s+)?send\s+(?P<body2>.+?)\s+to\s+(?P<who2>.+?)(?:\s+on\s+whatsapp)?$",
                    raw,
                    re.IGNORECASE,
                )
                if direct_send_to:
                    head = ""
                    msg_text = direct_send_to.group("body2").strip(" ,.'\"")
                    contact = direct_send_to.group("who2").strip(" ,.'\"")
                else:
                    head = raw

        for pat in (
            r"(?:with|for|to)\s+(?P<c>.+?)(?:\s+on\s+whatsapp)?$",
            r"open\s+(?:the\s+|a\s+)?(?:whatsapp\s+chat\s+(?:of|with|for)\s+)?(?P<c>.+?)\s+on\s+whatsapp",
            r"open\s+(?P<c>.+?)\s+chat(?:\s+on\s+whatsapp)?$",
        ):
            if contact:
                break
            m = re.search(pat, head, re.IGNORECASE)
            if m:
                c = re.sub(r"\b(?:whatsapp|chat|please|a|the|an|latest|new|person|someone)\b", " ", m.group("c"), flags=re.IGNORECASE)
                c = re.sub(r"\s+", " ", c).strip(" ,.'\"")
                if c:
                    contact = c

        return contact, msg_text

    @staticmethod
    def resolve_send_payload(raw_text: str) -> str:
        """Convert natural emoji phrases ('a funny emoji') to real Unicode emojis while preserving literal text."""
        txt = " ".join((raw_text or "").strip().split())
        if not txt:
            return ""
        low = re.sub(r"^(?:a|an|the|some|one)\s+", "", txt.lower()).strip()
        if "emoji" in low or "emoticon" in low or "smiley" in low:
            emoji_rules = (
                (("funny", "laugh", "haha", "lol", "hilarious", "comedy", "joke", "rofl"), "😂"),
                (("heart", "love", "romantic"), "❤️"),
                (("thumbs up", "like", "approve", "good job", "nice"), "👍"),
                (("fire", "lit", "hot"), "🔥"),
                (("sad", "cry", "tears"), "😢"),
                (("angry", "mad"), "😠"),
                (("clap", "congrats", "bravo"), "👏"),
                (("party", "celebrate"), "🎉"),
                (("wink",), "😉"),
                (("ok", "okay"), "👌"),
                (("cool", "sunglasses"), "😎"),
                (("smile", "happy", "cute", "sweet", "warm"), "😊"),
            )
            for keys, sym in emoji_rules:
                if any(k in low for k in keys):
                    return sym
            return "😊"
        return txt

    def _focus_and_send_in_chat(self, *, message_text: str, win: dict, app_label: str = "WhatsApp") -> ToolResult:
        _ensure_dpi_aware()
        hwnd = int(win.get("hwnd") or 0)
        if hwnd:
            bring_window_to_front(hwnd, maximize=bool(win.get("is_minimized")))
            time.sleep(0.18)

        from ..adaptive_screen_agent import get_active_window_context

        win_ctx = get_active_window_context(prefer_non_vortex=True)
        wL, wT, wR, wB = win_ctx.get("rect") or win.get("rect") or [0, 0, 1920, 1032]
        wW, wH = max(1, wR - wL), max(1, wB - wT)

        focused_composer = False
        for hint in ("Type a message", "Message"):
            box = self._find_uia_element_center(hint)
            if box and box[0] > (wL + int(wW * 0.30)) and box[1] > (wT + int(wH * 0.45)):
                ctypes.windll.user32.SetCursorPos(box[0], box[1])
                time.sleep(0.04)
                self._mouse_click_here("left")
                focused_composer = True
                break

        if not focused_composer and wW >= 600 and wH >= 320:
            cx = wL + int(wW * 0.58)
            cy = max(wT + 140, wB - 48)
            ctypes.windll.user32.SetCursorPos(cx, cy)
            time.sleep(0.04)
            self._mouse_click_here("left")

        time.sleep(0.10)
        send_unicode_text(message_text)
        time.sleep(0.10)
        send_hotkey("enter")
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Sent \"{message_text}\" in {app_label}.",
            data=[{"action": "whatsapp_send", "contact": "", "text": message_text, "message_sent": True}],
        )

    def _maybe_handle_active_messaging_send(self, query: str) -> ToolResult | None:
        from ..adaptive_screen_agent import _parse_circled_send_text, get_active_window_context

        is_send, send_body = _parse_circled_send_text(query)
        if not is_send or not send_body:
            return None

        win = get_active_window_context(prefer_non_vortex=True)
        app = str(win.get("app") or "").lower()
        title = str(win.get("title") or "").lower()
        messaging_apps = {"whatsapp", "telegram", "slack", "discord", "teams"}
        if app not in messaging_apps and not any(k in title for k in messaging_apps):
            return None

        resolved_msg = self.resolve_send_payload(send_body)
        if not resolved_msg:
            return None
        return self._focus_and_send_in_chat(
            message_text=resolved_msg,
            win=win,
            app_label=app.title() if app else (win.get("title") or "Chat"),
        )

    def _handle_whatsapp_action(self, query: str) -> ToolResult:
        _ensure_dpi_aware()
        contact, raw_msg_text = self._extract_whatsapp_intent(query)
        message_text = self.resolve_send_payload(raw_msg_text) if raw_msg_text else ""

        # 1. Focus existing WhatsApp window cleanly or launch it without touching caption close controls
        wa_cfg = APP_CATALOG["whatsapp"]
        win = find_matching_window(
            aliases=wa_cfg.get("aliases", []),
            focus_titles=wa_cfg.get("focus_titles", []),
            process_names=wa_cfg.get("process_names", []),
            target_name="whatsapp",
        )
        if win:
            bring_window_to_front(win["hwnd"], maximize=bool(win.get("is_minimized")))
            time.sleep(0.22)
        else:
            subprocess.Popen(["cmd.exe", "/c", "start", "", "whatsapp:"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False)
            for _ in range(8):
                time.sleep(0.25)
                win = find_matching_window(
                    aliases=wa_cfg.get("aliases", []),
                    focus_titles=wa_cfg.get("focus_titles", []),
                    process_names=wa_cfg.get("process_names", []),
                    target_name="whatsapp",
                )
                if win:
                    bring_window_to_front(win["hwnd"], maximize=True)
                    time.sleep(0.22)
                    break

        if not contact:
            from ..adaptive_screen_agent import _parse_circled_send_text

            is_send, direct_body = _parse_circled_send_text(query)
            resolved_direct = self.resolve_send_payload(direct_body) if (is_send and direct_body) else message_text
            if resolved_direct and win:
                return self._focus_and_send_in_chat(message_text=resolved_direct, win=win, app_label="WhatsApp")
            send_hotkey("ctrl", "f")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Opened WhatsApp and focused chat search. Tell me which contact name to open and what message to send.",
                data=[{"action": "whatsapp_ready", "contact": "", "message_sent": False}],
            )

        # 2. Search contact via Ctrl+F cleanly and open the matching chat item
        send_hotkey("ctrl", "f")
        time.sleep(0.14)
        send_hotkey("ctrl", "a")
        time.sleep(0.04)
        send_hotkey("backspace")
        time.sleep(0.05)
        send_unicode_text(contact)
        time.sleep(0.45)

        clicked_chat = self._find_uia_element_center(contact)
        if clicked_chat:
            cx, cy, _el = clicked_chat
            ctypes.windll.user32.SetCursorPos(cx, cy)
            time.sleep(0.04)
            self._mouse_click_here("left")
        else:
            send_hotkey("down")
            time.sleep(0.08)
            send_hotkey("enter")
        time.sleep(0.28)

        if not message_text:
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Opened WhatsApp chat for '{contact}'. Tell me what message to send when ready.",
                data=[{"action": "whatsapp_open_chat", "contact": contact, "message_sent": False}],
            )

        composer = self._find_uia_element_center("Type a message")
        if composer:
            ctypes.windll.user32.SetCursorPos(composer[0], composer[1])
            time.sleep(0.04)
            self._mouse_click_here("left")
            time.sleep(0.08)

        send_unicode_text(message_text)
        time.sleep(0.08)
        send_hotkey("enter")
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Opened WhatsApp chat for '{contact}' and sent your message.",
            data=[{"action": "whatsapp_send", "contact": contact, "text": message_text, "message_sent": True}],
        )

    def _detect_target_app(self, text: str) -> str | None:
        lowered = text.lower()
        for app_key, config in APP_CATALOG.items():
            for alias in config.get("aliases", []):
                if re.search(rf"\b{re.escape(alias)}\b", lowered):
                    return app_key
        return None
