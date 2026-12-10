from __future__ import annotations

from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib

from django.conf import settings

from .base import BaseTool, ToolResult


TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".py",
    ".json",
    ".csv",
    ".yml",
    ".yaml",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".cjs",
    ".log",
}
ALLOWED_DOCUMENT_EXTENSIONS = TEXT_EXTENSIONS | {".docx", ".pdf"}
BLOCKED_SENSITIVE_NAMES = {
    ".env",
    ".env.local",
    "security_config.json",
    "db.sqlite3",
    "id_rsa",
    "id_ed25519",
}


def _approved_roots() -> list[Path]:
    home = Path.home()
    roots = [
        Path(settings.REPO_ROOT).resolve(),
        (home / "Desktop").resolve(),
        (home / "Documents").resolve(),
        (home / "Downloads").resolve(),
    ]
    unique: list[Path] = []
    for root in roots:
        if root.exists() and root not in unique:
            unique.append(root)
    return unique


def _is_sensitive_path(candidate: Path) -> bool:
    name = candidate.name.lower()
    if name in BLOCKED_SENSITIVE_NAMES or name.startswith(".env"):
        return True
    if candidate.suffix.lower() in {".pem", ".key", ".p12", ".pfx"}:
        return True
    if any(part.lower() in {".git", ".ssh", ".venv", "node_modules"} for part in candidate.parts):
        return True
    return False


def _extract_docx_text(path: Path, limit: int = 8000) -> str:
    with zipfile.ZipFile(path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for para in root.iter():
        if para.tag.endswith("}p"):
            chunks = [node.text for node in para.iter() if node.tag.endswith("}t") and node.text]
            if chunks:
                paragraphs.append("".join(chunks))
    return "\n".join(paragraphs)[:limit]


def _decode_pdf_literal(raw_bytes: bytes) -> str:
    text = raw_bytes.decode("latin-1", errors="ignore")
    out: list[str] = []
    idx = 0
    while idx < len(text):
        ch = text[idx]
        if ch == "\\" and idx + 1 < len(text):
            nxt = text[idx + 1]
            mapping = {"n": "\n", "r": "\n", "t": "\t", "(": "(", ")": ")", "\\": "\\"}
            if nxt in mapping:
                out.append(mapping[nxt])
                idx += 2
                continue
        out.append(ch)
        idx += 1
    return "".join(out)


def _extract_pdf_text(path: Path, limit: int = 8000) -> str:
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages[:15]]
        return "\n".join(pages).strip()[:limit]
    except Exception:
        pass

    raw = path.read_bytes()
    extracted: list[str] = []
    stream_re = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
    literal_re = re.compile(rb"\((?:\\.|[^\\()])*\)")

    for match in stream_re.finditer(raw):
        chunk = match.group(1)
        for decoder in (zlib.decompress, lambda b: b):
            try:
                content = decoder(chunk)
                if b"BT" not in content and b"Tj" not in content and b"TJ" not in content:
                    continue
                for lit in literal_re.finditer(content):
                    piece = _decode_pdf_literal(lit.group(0)[1:-1]).strip()
                    if piece:
                        extracted.append(piece)
                break
            except Exception:
                continue

    joined = " ".join(extracted)
    return re.sub(r"\s+", " ", joined).strip()[:limit]


class DocumentReaderTool(BaseTool):
    name = "document_reader"

    def run(self, query: str) -> ToolResult:
        raw_path = self._extract_path(query)
        if not raw_path:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No file path was detected in the request.",
                error="Specify a file in your workspace, Desktop, Documents, or Downloads (e.g., README.md, report.pdf, notes.docx).",
            )

        roots = _approved_roots()
        candidate = self._resolve_candidate(raw_path, query, roots)
        if candidate is None:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Document '{raw_path}' could not be found.",
                error="File was not found in workspace, Desktop, Documents, or Downloads.",
            )

        if _is_sensitive_path(candidate) or not any(root == candidate or root in candidate.parents for root in roots):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Document read was blocked.",
                error="Requested path is sensitive or outside approved folders (workspace, Desktop, Documents, Downloads).",
            )

        ext = candidate.suffix.lower()
        if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Document type is not supported yet.",
                error="Supported file types: text/code files, PDF (.pdf), and Word (.docx).",
            )

        try:
            if ext == ".docx":
                content = _extract_docx_text(candidate)
            elif ext == ".pdf":
                content = _extract_pdf_text(candidate)
            else:
                content = candidate.read_text(encoding="utf-8", errors="ignore")[:8000]
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Failed to read {candidate.name}.",
                error=str(exc),
            )

        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Read document {candidate.name}.",
            data=[{"title": candidate.name, "path": str(candidate), "content": content}],
            sources=[{"title": candidate.name, "url": str(candidate), "source": "local_file"}],
        )

    def _resolve_candidate(self, raw_path: str, query: str, roots: list[Path]) -> Path | None:
        raw_obj = Path(raw_path)
        if raw_obj.is_absolute():
            resolved = raw_obj.resolve()
            return resolved if resolved.is_file() else None

        lowered = query.lower()
        ordered_roots = list(roots)
        for folder_hint in ("downloads", "documents", "desktop"):
            if folder_hint in lowered:
                ordered_roots.sort(key=lambda r: (0 if r.name.lower() == folder_hint else 1))
                break

        for root in ordered_roots:
            direct = (root / raw_path).resolve()
            if direct.is_file() and (root == direct or root in direct.parents):
                return direct

        target_name = Path(raw_path).name
        skip_parts = {"node_modules", ".venv", ".git", "dist", "__pycache__"}
        for root in ordered_roots:
            try:
                for p in root.rglob(target_name):
                    if p.is_file() and not any(part in skip_parts for part in p.parts):
                        return p.resolve()
            except Exception:
                continue
        return None

    def _extract_path(self, query: str) -> str:
        match = re.search(
            r"([A-Za-z0-9_./:\\-]+\.(?:txt|md|py|json|csv|ya?ml|jsx?|tsx?|cjs|log|pdf|docx))\b",
            query,
            re.IGNORECASE,
        )
        if match:
            return match.group(1).strip("\"' ")
        return ""
