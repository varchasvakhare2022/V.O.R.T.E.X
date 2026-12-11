from __future__ import annotations

import json
import re
from typing import Callable

from .base import BaseTool, ToolResult
from .screen_observer import ScreenObserverTool, run_windows_ocr


DIAGRAM_KINDS = ("model", "flow", "bars", "timeline", "table", "molecule", "math", "quiz")
VALID_SHAPES = {"box", "sphere", "cylinder", "cone", "torus"}
VALID_MOTIONS = {"spin", "orbit", "slide", "pulse"}
VALID_TONES = {"accent", "teal", "amber", "coral", "lilac", "sky", "lime", "red", "white"}


def find_ocr_target_boxes(query: str, ocr_words: list[dict]) -> list[dict]:
    """Locate on-screen bounding boxes matching the requested UI target phrase."""
    stop = {"ring", "point", "show", "me", "where", "the", "button", "icon", "menu", "link", "is", "on", "screen", "highlight", "spotlight", "how", "do", "i", "click"}
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_+-]+", query or "") if t.lower() not in stop and len(t) >= 2]
    if not tokens or not ocr_words:
        return []

    matches: list[dict] = []
    for w in ocr_words:
        txt = str(w.get("text") or "").strip()
        if not txt:
            continue
        low = txt.lower()
        score = sum(2 if low == tok else 1 for tok in tokens if tok in low)
        if score > 0:
            matches.append(
                {
                    "text": txt,
                    "x": int(w.get("x", 0)),
                    "y": int(w.get("y", 0)),
                    "w": max(18, int(w.get("w", 40))),
                    "h": max(16, int(w.get("h", 22))),
                    "score": score,
                }
            )
    matches.sort(key=lambda m: m["score"], reverse=True)
    return matches[:3]


def _default_diagram_fallback(kind: str, query: str) -> dict:
    q = (query or "Concept").strip()
    low = q.lower()
    if kind == "model":
        return {
            "kind": "model",
            "title": q[:48],
            "parts": [
                {"shape": "sphere", "at": [0, 0, 0], "size": [1.05, 1.05, 1.05], "tone": "accent", "label": "Core"},
                {"shape": "torus", "at": [0, 0, 0], "size": [2.2, 2.2, 2.2], "rot": [55, 0, 15], "tone": "sky", "motion": {"do": "spin", "axis": "y", "secs": 5}},
                {"shape": "sphere", "at": [1.1, 0.2, 0], "size": [0.34, 0.34, 0.34], "tone": "amber", "motion": {"do": "orbit", "axis": "y", "around": [0, 0, 0], "secs": 4}, "label": "Node"},
            ],
        }
    if kind == "flow":
        return {
            "kind": "flow",
            "title": q[:48],
            "nodes": [
                {"id": "in", "text": "Input / Trigger", "shape": "round", "tone": "teal"},
                {"id": "proc", "text": "VORTEX Engine", "shape": "box", "tone": "accent"},
                {"id": "out", "text": "Verified Output", "shape": "round", "tone": "lime"},
            ],
            "links": [
                {"from": "in", "to": "proc", "label": "parse", "flow": True},
                {"from": "proc", "to": "out", "label": "execute", "flow": True},
            ],
        }
    if kind == "bars":
        return {
            "kind": "bars",
            "title": q[:48],
            "unit": "%",
            "bars": [
                {"label": "Performance", "value": 92, "tone": "accent"},
                {"label": "Efficiency", "value": 85, "tone": "sky"},
                {"label": "Security", "value": 98, "tone": "lime"},
            ],
        }
    if kind == "timeline":
        return {
            "kind": "timeline",
            "title": q[:48],
            "events": [
                {"when": "Phase 1", "text": "Initial capture & analysis"},
                {"when": "Phase 2", "text": "Core synthesis & validation"},
                {"when": "Phase 3", "text": "Live verification & delivery"},
            ],
        }
    if kind == "molecule":
        if "water" in low or "h2o" in low:
            return {"kind": "molecule", "title": "Water (H2O)", "atoms": ["H", "O", "H"], "formula": "H2O", "note": "Bent 104.5° polar covalent bond"}
        if "methane" in low or "ch4" in low:
            return {"kind": "molecule", "title": "Methane (CH4)", "atoms": ["H", "C", "H", "H", "H"], "formula": "CH4", "note": "Tetrahedral 109.5° nonpolar structure"}
        return {"kind": "molecule", "title": "Benzene (C6H6)", "atoms": ["C", "C", "C", "C", "C", "C"], "formula": "C6H6", "note": "Aromatic 6-carbon ring", "ring": True}
    if kind == "math":
        return {
            "kind": "math",
            "title": q[:48],
            "steps": [
                {"tex": "a^2 + b^2 = c^2", "note": "Base quadratic / geometric relation"},
                {"tex": "c = sqrt(a^2 + b^2)", "note": "Solve for target variable"},
            ],
        }
    if kind == "quiz":
        return {
            "kind": "quiz",
            "title": f"Quick Check: {q[:36]}",
            "questions": [
                {
                    "text": "Which signal does VORTEX verify before executing high-risk actions?",
                    "options": ["Policy confirmation & owner presence", "Random timer only", "Clipboard history"],
                    "answer": "Policy confirmation & owner presence",
                    "explain": "Phase 1 Policy requires explicit confirmation for risky operations.",
                }
            ],
        }
    return {
        "kind": "table",
        "title": q[:48],
        "columns": ["Component", "Role", "Status"],
        "rows": [
            ["Vision Guard", "24/7 Face & Liveness", "Active"],
            ["Voice Sentinel", "Always-On Speech & ID", "Ready"],
            ["Task Engine", "Tools, OCR & Diagrams", "Online"],
        ],
    }


def _infer_diagram_kind(lowered: str) -> str:
    if any(k in lowered for k in ("3d", "cube", "sphere", "torus", "cone", "orbit", "model")):
        return "model"
    if any(k in lowered for k in ("flow", "flowchart", "architecture", "pipeline", "diagram")):
        return "flow"
    if any(k in lowered for k in ("bar chart", "bars", "bar graph", "histogram")):
        return "bars"
    if any(k in lowered for k in ("timeline", "history", "roadmap", "milestones")):
        return "timeline"
    if any(k in lowered for k in ("molecule", "chemistry", "chemical", "h2o", "benzene", "smiles", "atom")):
        return "molecule"
    if any(k in lowered for k in ("math", "equation", "solve step", "derivative", "integral", "formula")):
        return "math"
    if any(k in lowered for k in ("quiz", "test me", "flashcard")):
        return "quiz"
    return "table"


def _validate_diagram(raw: dict, fallback_kind: str, query: str) -> dict:
    if not isinstance(raw, dict):
        return _default_diagram_fallback(fallback_kind, query)
    kind = str(raw.get("kind") or fallback_kind).lower()
    if kind not in DIAGRAM_KINDS:
        kind = fallback_kind
    out = dict(raw)
    out["kind"] = kind
    out["title"] = str(out.get("title") or query)[:60]
    if kind == "model":
        valid_parts = []
        for p in (out.get("parts") or [])[:16]:
            if not isinstance(p, dict):
                continue
            shape = str(p.get("shape") or "box").lower()
            if shape not in VALID_SHAPES:
                shape = "box"
            tone = str(p.get("tone") or "accent").lower()
            if tone not in VALID_TONES:
                tone = "accent"
            part = {
                "shape": shape,
                "at": list(p.get("at") or [0, 0, 0])[:3],
                "size": list(p.get("size") or [1, 1, 1])[:3],
                "rot": list(p.get("rot") or [0, 0, 0])[:3],
                "tone": tone,
                "label": str(p.get("label") or "")[:28],
            }
            motion = p.get("motion")
            if isinstance(motion, dict) and str(motion.get("do") or "") in VALID_MOTIONS:
                part["motion"] = motion
            valid_parts.append(part)
        if not valid_parts:
            return _default_diagram_fallback("model", query)
        out["parts"] = valid_parts
    return out


class VisualSketchTool(BaseTool):
    """Generates rich 3D/diagram/quiz cards AND live OCR screen-overlay annotations ('Show me how')."""

    name = "visual_sketch"

    def run(self, query: str, *, llm_generate_fn: Callable[[str, str], str] | None = None) -> ToolResult:
        lowered = (query or "").lower().strip()
        wants_screen_point = any(
            tok in lowered
            for tok in ("point at", "ring ", "highlight ", "spotlight ", "on my screen", "where is the", "show me how to click", "draw on screen")
        )
        if wants_screen_point:
            return self._build_screen_guide(query)

        kind = _infer_diagram_kind(lowered)
        diagram = None
        if llm_generate_fn is not None:
            sys_prompt = (
                "Return ONLY valid compact JSON (no markdown fences) for an interactive visual card. "
                f"Use kind='{kind}'. Allowed keys: title, and for model: parts:[{{shape(box|sphere|cylinder|cone|torus),at:[x,y,z],size:[w,h,d],tone,label,motion:{{do(spin|orbit|pulse),axis:'y',secs:4}}}}]; "
                "for flow: nodes:[{{id,text,tone}}], links:[{{from,to,label}}]; "
                "for bars: unit, bars:[{{label,value,tone}}]; "
                "for timeline: events:[{{when,text}}]; "
                "for table: columns:[...], rows:[[...]]; "
                "for math: steps:[{{tex,note}}]; "
                "for molecule: title, formula, atoms:[...], note, ring(bool); "
                "for quiz: questions:[{{text,options:[...],answer,explain}}]."
            )
            try:
                raw_text = llm_generate_fn(sys_prompt, f"Build a clean {kind} diagram for: {query}")
                m = re.search(r"\{.*\}", raw_text or "", re.DOTALL)
                if m:
                    diagram = _validate_diagram(json.loads(m.group(0)), kind, query)
            except Exception:
                diagram = None

        if diagram is None:
            diagram = _default_diagram_fallback(kind, query)

        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Created interactive {diagram['kind']} visual card: {diagram.get('title', query)}.",
            data=[{"action": "visual_diagram", "diagram": diagram}],
        )

    def _build_screen_guide(self, query: str) -> ToolResult:
        try:
            shot = ScreenObserverTool()._capture_screenshot()
        except Exception:
            shot = ""
        ocr = run_windows_ocr(shot, include_words=True) if shot else {"words": [], "lines": []}
        hits = find_ocr_target_boxes(query, ocr.get("words") or [])
        annotations = []
        for idx, hit in enumerate(hits, start=1):
            annotations.append(
                {
                    "id": f"mark-{idx}",
                    "kind": "ring" if idx == 1 else "arrow",
                    "x": hit["x"],
                    "y": hit["y"],
                    "w": hit["w"],
                    "h": hit["h"],
                    "label": hit["text"],
                    "step": idx,
                    "tone": "accent" if idx == 1 else "sky",
                }
            )
        if not annotations:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Couldn't find matching text on screen to ring right now.",
                error="No matching visible label was returned by Windows OCR.",
            )
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Highlighted '{annotations[0]['label']}' directly on your screen ({annotations[0]['x']}, {annotations[0]['y']}).",
            data=[{"action": "screen_annotations", "annotations": annotations}],
        )
