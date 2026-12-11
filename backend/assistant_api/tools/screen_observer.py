from __future__ import annotations

import base64
import ctypes
from datetime import datetime
import json
from pathlib import Path
import subprocess

from PIL import ImageGrab
import requests
from django.conf import settings

from .base import BaseTool, ToolResult


def run_windows_ocr(image_path: str | Path, *, include_words: bool = False) -> dict:
    """
    Extract on-screen text and optional word bounding boxes offline via native
    Windows WinRT OCR (Windows.Media.Ocr.OcrEngine).
    """
    safe_path = str(Path(image_path).resolve()).replace("'", "''")
    include_words_flag = "$true" if include_words else "$false"
    ps_script = rf"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]
Function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{safe_path}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {{
    @{{ ocr_text = ''; lines = @(); words = @() }} | ConvertTo-Json -Compress
    exit 0
}}
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @()
$words = @()
$wantWords = {include_words_flag}
foreach ($line in $res.Lines) {{
    if ($line.Text) {{ $lines += $line.Text }}
    if ($wantWords) {{
        foreach ($w in $line.Words) {{
            $r = $w.BoundingRect
            $words += @{{
                text = $w.Text
                x = [int][Math]::Round($r.X)
                y = [int][Math]::Round($r.Y)
                w = [int][Math]::Round($r.Width)
                h = [int][Math]::Round($r.Height)
            }}
        }}
    }}
}}
@{{ ocr_text = $res.Text; lines = $lines; words = $words }} | ConvertTo-Json -Compress -Depth 4
"""
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=9,
            check=False,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return {"ocr_text": "", "lines": [], "words": []}
        parsed = json.loads(raw)
        lines = parsed.get("lines") or []
        if isinstance(lines, str):
            lines = [lines]
        words = parsed.get("words") or []
        if isinstance(words, dict):
            words = [words]
        return {
            "ocr_text": str(parsed.get("ocr_text") or "").strip(),
            "lines": [str(item) for item in lines if item],
            "words": words if isinstance(words, list) else [],
        }
    except Exception:
        return {"ocr_text": "", "lines": [], "words": []}


def get_foreground_uia_controls(limit: int = 24) -> list[str]:
    """Read visible interactive UI Automation control names from the foreground window."""
    ps_script = rf"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public class WinFgList {{
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
}}
'@ -ErrorAction SilentlyContinue
$fg = [WinFgList]::GetForegroundWindow()
if ($fg -eq [System.IntPtr]::Zero) {{ '[]'; exit 0 }}
try {{
  $root = [System.Windows.Automation.AutomationElement]::FromHandle($fg)
  $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  $names = New-Object System.Collections.Generic.List[string]
  $seen = @{{}}
  $limit = [Math]::Min($all.Count, 260)
  for ($i = 0; $i -lt $limit; $i++) {{
    $el = $all.Item($i)
    $name = ($el.Current.Name | Out-String).Trim()
    if ([string]::IsNullOrWhiteSpace($name) -or $name.Length -lt 2 -or $name.Length -gt 64) {{ continue }}
    if (-not $seen.ContainsKey($name)) {{
      $seen[$name] = $true
      $names.Add($name)
      if ($names.Count -ge {int(limit)}) {{ break }}
    }}
  }}
  $names | ConvertTo-Json -Compress
}} catch {{
  '[]'
}}
"""
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if isinstance(data, str):
            return [data]
        return [str(x) for x in data if x] if isinstance(data, list) else []
    except Exception:
        return []


def analyze_image_with_ollama_vision(image_path: str | Path, prompt: str) -> str:
    """Optional multimodal Vision LLM check when VORTEX_VISION_MODEL is configured in Ollama."""
    vision_model = getattr(settings, "VORTEX_VISION_MODEL", "").strip()
    if not vision_model or getattr(settings, "VORTEX_LLM_PROVIDER", "ollama") != "ollama":
        return ""
    try:
        img_b64 = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        resp = requests.post(
            f"{settings.VORTEX_OLLAMA_BASE_URL.rstrip('/')}/api/chat",
            json={
                "model": vision_model,
                "messages": [{"role": "user", "content": prompt, "images": [img_b64]}],
                "stream": False,
            },
            timeout=35,
        )
        if resp.ok:
            return ((resp.json().get("message") or {}).get("content") or "").strip()
    except Exception:
        return ""
    return ""


class ScreenObserverTool(BaseTool):
    name = "screen_observer"

    def run(self, query: str) -> ToolResult:
        if not getattr(settings, "VORTEX_SCREEN_OBSERVER_ENABLED", True):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Screen observer is disabled.",
                error="VORTEX_SCREEN_OBSERVER_ENABLED is false.",
            )

        lowered = query.lower()
        if any(
            token in lowered
            for token in (
                "screen",
                "display",
                "screenshot",
                "what is on screen",
                "what's on screen",
                "active app",
                "read screen",
                "error on",
            )
        ):
            return self._observe_screen(query=query)

        return ToolResult(
            name=self.name,
            success=False,
            summary="No screen observation action was detected.",
            error="Supported observation covers screen capture, active window title, UI controls, and Windows OCR.",
        )

    def _observe_screen(self, *, query: str = "") -> ToolResult:
        user32 = ctypes.windll.user32
        width = user32.GetSystemMetrics(0)
        height = user32.GetSystemMetrics(1)
        handle = user32.GetForegroundWindow()
        title = ""
        if handle:
            length = user32.GetWindowTextLengthW(handle)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(handle, buffer, length + 1)
            title = buffer.value.strip()

        screenshot_path = self._capture_screenshot()
        ocr = run_windows_ocr(screenshot_path, include_words=False) if screenshot_path else {"ocr_text": "", "lines": []}
        ocr_text = ocr.get("ocr_text", "")[:3200]
        controls = get_foreground_uia_controls(limit=24)
        vision_notes = (
            analyze_image_with_ollama_vision(screenshot_path, query or "Describe what is visible on screen.")
            if screenshot_path
            else ""
        )

        return ToolResult(
            name=self.name,
            success=True,
            summary="Observed the current screen state with OCR and UI controls.",
            data=[
                {
                    "action": "observe_screen",
                    "screen_width": width,
                    "screen_height": height,
                    "active_window_title": title,
                    "screenshot_path": screenshot_path,
                    "ocr_text": ocr_text,
                    "ocr_lines": ocr.get("lines", [])[:40],
                    "visible_controls": controls,
                    "vision_analysis": vision_notes,
                }
            ],
            sources=[{"title": "latest_screen_capture", "url": screenshot_path}] if screenshot_path else [],
        )

    def _capture_screenshot(self) -> str:
        capture_dir = Path(settings.REPO_ROOT) / "data" / "screen_captures"
        capture_dir.mkdir(parents=True, exist_ok=True)
        filename = f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        target = capture_dir / filename
        image = ImageGrab.grab(all_screens=True)
        image.save(target)
        return str(target)

    def observe_region(
        self,
        *,
        x: int,
        y: int,
        w: int,
        h: int,
        query: str = "",
        include_vision: bool = True,
    ) -> dict:
        """Capture and inspect a user-circled / snipped screen region for Circle-to-Ask."""
        capture_dir = Path(settings.REPO_ROOT) / "data" / "screen_captures"
        capture_dir.mkdir(parents=True, exist_ok=True)
        left = max(0, int(x))
        top = max(0, int(y))
        right = max(left + 16, left + int(w))
        bottom = max(top + 16, top + int(h))

        image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
        filename = f"region_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        target = capture_dir / filename
        image.save(target)

        ocr = run_windows_ocr(target, include_words=False)
        vision = (
            analyze_image_with_ollama_vision(
                target,
                query or "Describe and explain what is inside this selected screen region.",
            )
            if include_vision
            else ""
        )
        return {
            "region": {"x": left, "y": top, "w": right - left, "h": bottom - top},
            "screenshot_path": str(target),
            "ocr_text": ocr.get("ocr_text", "")[:2400],
            "ocr_lines": ocr.get("lines", [])[:25],
            "vision_analysis": vision,
        }
