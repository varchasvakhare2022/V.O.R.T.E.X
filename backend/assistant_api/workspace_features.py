from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import threading
import time
import uuid

from django.conf import settings


SKILL_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", re.DOTALL)
SECRET_PATTERNS = (
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9._-]{10,}['\"]?"), r"\1=[REDACTED]"),
)
UNSAFE_SKILL_PATTERNS = (
    "rm -rf",
    "format c:",
    "del /f /s /q",
    "cipher /w",
    "steal password",
    "keylogger",
    "reverse shell",
    "curl | sh",
    "iex(",
)


def redact_secrets(text: str | None) -> str:
    """Scrub API keys, tokens, and credential patterns before persistence or diagnostics export."""
    out = str(text or "")
    for pat, repl in SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def slugify_skill_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return cleaned[:48].strip("-")


class SkillLibrary:
    """Persistent SKILL.md library stored locally under data/skills/<slug>/SKILL.md."""

    def __init__(self, *, data_dir: Path | None = None) -> None:
        base = Path(data_dir) if data_dir else Path(settings.REPO_ROOT) / "data"
        self.skills_dir = base / "skills"
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _skill_file(self, slug: str) -> Path:
        return self.skills_dir / slug / "SKILL.md"

    @staticmethod
    def parse_skill_md(raw_text: str, fallback_name: str = "") -> dict:
        m = SKILL_FRONTMATTER_RE.match(raw_text or "")
        meta: dict[str, str] = {}
        body = raw_text.strip()
        if m:
            head_raw, body = m.group(1), m.group(2).strip()
            for line in head_raw.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip().strip("\"'")
        name = (meta.get("name") or fallback_name or "Unnamed Skill")[:60]
        desc = (meta.get("description") or (body.splitlines()[0] if body else "Reusable procedure."))[:200]
        return {"name": name, "description": desc, "steps": body}

    def list_skills(self) -> list[dict]:
        items: list[dict] = []
        if not self.skills_dir.is_dir():
            return items
        for entry in sorted(self.skills_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            md = entry / "SKILL.md"
            if not md.is_file():
                continue
            try:
                parsed = self.parse_skill_md(md.read_text(encoding="utf-8"), fallback_name=entry.name)
                items.append(
                    {
                        "slug": entry.name,
                        "name": parsed["name"],
                        "description": parsed["description"],
                        "steps": parsed["steps"],
                        "updated_at": md.stat().st_mtime,
                    }
                )
            except Exception:
                continue
        items.sort(key=lambda x: x["updated_at"], reverse=True)
        return items

    def read_skill(self, name_or_slug: str) -> dict | None:
        slug = slugify_skill_name(name_or_slug)
        if not slug:
            return None
        md = self._skill_file(slug)
        if not md.is_file():
            return None
        parsed = self.parse_skill_md(md.read_text(encoding="utf-8"), fallback_name=slug)
        return {"slug": slug, "path": str(md), **parsed}

    def save_skill(self, *, name: str, description: str, steps: str) -> dict:
        slug = slugify_skill_name(name)
        if not slug:
            raise ValueError("Skill name must contain letters or numbers.")
        safe_desc = redact_secrets(" ".join((description or "").split()))[:200]
        safe_steps = redact_secrets((steps or "").strip())[:6000]
        if not safe_desc or not safe_steps:
            raise ValueError("Skill description and steps are required.")
        lowered_check = f"{name}\n{safe_desc}\n{safe_steps}".lower()
        for bad in UNSAFE_SKILL_PATTERNS:
            if bad in lowered_check:
                raise ValueError(f"Blocked unsafe skill pattern: {bad}")

        with self._lock:
            target = self._skill_file(slug)
            created = not target.is_file()
            target.parent.mkdir(parents=True, exist_ok=True)
            content = (
                f"---\n"
                f"name: {json.dumps(name.strip()[:60])}\n"
                f"description: {json.dumps(safe_desc)}\n"
                f"---\n\n{safe_steps}\n"
            )
            target.write_text(content, encoding="utf-8")
        return {"slug": slug, "name": name.strip()[:60], "description": safe_desc, "steps": safe_steps, "created": created}

    def delete_skill(self, name_or_slug: str) -> bool:
        slug = slugify_skill_name(name_or_slug)
        if not slug:
            return False
        folder = self.skills_dir / slug
        if not folder.is_dir():
            return False
        with self._lock:
            for root, dirs, files in os.walk(folder, topdown=False):
                for f in files:
                    Path(root, f).unlink(missing_ok=True)
                for d in dirs:
                    Path(root, d).rmdir()
            folder.rmdir()
        return True


class BackgroundAgentManager:
    """Runs asynchronous maker/researcher/organizer background workers in isolated folders under data/agents/."""

    def __init__(self, *, data_dir: Path | None = None) -> None:
        base = Path(data_dir) if data_dir else Path(settings.REPO_ROOT) / "data"
        self.agents_dir = base / "agents"
        self.state_file = base / "agents_index.json"
        self.agents_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._runs: list[dict] = self._load()

    def _load(self) -> list[dict]:
        if not self.state_file.is_file():
            return []
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return raw[-30:]
        except Exception:
            pass
        return []

    def _save(self) -> None:
        self.state_file.write_text(json.dumps(self._runs[-30:], indent=2), encoding="utf-8")

    def list_runs(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in reversed(self._runs)]

    def launch(self, *, title: str, brief: str, agent_type: str = "researcher") -> dict:
        clean_title = re.sub(r'[\\/:*?"<>|]+', " ", (title or "Background Task").strip())[:56] or "Background Task"
        clean_brief = (brief or "").strip()[:4000]
        if not clean_brief:
            raise ValueError("Agent brief is required.")
        if agent_type not in {"researcher", "maker", "organizer"}:
            agent_type = "researcher"

        agent_id = f"ag-{uuid.uuid4().hex[:6]}"
        day = datetime.now().strftime("%Y-%m-%d")
        folder_slug = f"{day} {clean_title} {agent_id}".strip()
        work_dir = self.agents_dir / folder_slug
        work_dir.mkdir(parents=True, exist_ok=True)

        record = {
            "id": agent_id,
            "title": clean_title,
            "brief": clean_brief,
            "type": agent_type,
            "state": "working",
            "folder": str(work_dir),
            "files": [],
            "outcome": "",
            "error": "",
            "started_at": time.time(),
            "ended_at": None,
        }
        with self._lock:
            self._runs.append(record)
            self._save()

        thread = threading.Thread(
            target=self._execute_worker,
            args=(agent_id, clean_title, clean_brief, agent_type, work_dir),
            name=f"vortex-agent-{agent_id}",
            daemon=True,
        )
        thread.start()
        return dict(record)

    def _execute_worker(self, agent_id: str, title: str, brief: str, agent_type: str, work_dir: Path) -> None:
        files_made: list[dict] = []
        outcome = ""
        err_msg = ""
        state = "done"

        try:
            from .views import get_assistant_service

            svc = get_assistant_service()
            parts: list[str] = [f"# {title}\n\nRequest: {brief}\n"]
            tool_notes: list[str] = []

            if any(tok in brief.lower() for tok in ("research", "news", "latest", "search", "find", "compare")):
                try:
                    res = svc.tool_registry.web_search.run(brief)
                    if res.success and res.summary:
                        tool_notes.append(f"## Web Findings\n{res.summary}")
                        for src in res.sources[:5]:
                            url = src.get("url")
                            if url:
                                tool_notes.append(f"- [{src.get('title') or url}]({url})")
                except Exception:
                    pass

            prompt_txt = (
                f"Background {agent_type} agent assignment: {brief}\n\n"
                + ("\n".join(tool_notes) + "\n\n" if tool_notes else "")
                + "Write a clean, well-structured, practical deliverable report in Markdown."
            )
            generated = ""
            if svc.provider is not None:
                try:
                    generated = svc.provider.generate(
                        "You are VORTEX Background Worker. Write concise, practical markdown deliverables with concrete structure.",
                        prompt_txt,
                    )
                except Exception:
                    generated = ""
            if not generated:
                generated = "\n".join(tool_notes) or f"Completed preparation summary for: {brief}"

            parts.append(redact_secrets(generated))
            report_file = work_dir / "report.md"
            report_file.write_text("\n\n".join(parts), encoding="utf-8")
            files_made.append({"name": report_file.name, "path": str(report_file), "size": report_file.stat().st_size})
            outcome = generated.splitlines()[0].strip()[:180] or f"Completed {title} in report.md"
        except Exception as exc:
            state = "failed"
            err_msg = str(exc) or "Worker failed"

        with self._lock:
            for r in self._runs:
                if r["id"] == agent_id:
                    r["state"] = state
                    r["files"] = files_made
                    r["outcome"] = outcome
                    r["error"] = err_msg
                    r["ended_at"] = time.time()
                    break
            self._save()

        try:
            from .proactive import get_proactive_engine

            pe = get_proactive_engine()
            if state == "done":
                pe.emit_external_event(
                    "agent_update",
                    f"Agent Done: {title}",
                    outcome or f"Saved {len(files_made)} file(s) in {work_dir.name}.",
                    f"Background agent finished {title}. Report is ready.",
                    meta={"agent_id": agent_id, "folder": str(work_dir), "files": files_made},
                )
            else:
                pe.emit_external_event(
                    "agent_update",
                    f"Agent Failed: {title}",
                    err_msg,
                    f"Background agent for {title} could not finish.",
                    meta={"agent_id": agent_id},
                )
        except Exception:
            pass

    def open_artifact(self, target_path: str) -> bool:
        p = Path(target_path).resolve()
        if not str(p).startswith(str(self.agents_dir.resolve())) or not p.exists():
            return False
        if sys.platform == "win32":
            os.startfile(str(p))
            return True
        subprocess.Popen(["xdg-open", str(p)])
        return True


class ScheduledJobStore:
    """Autonomous recurring & one-off scheduled background jobs (data/jobs.json) with missed-run catch-up."""

    def __init__(self, *, data_dir: Path | None = None) -> None:
        base = Path(data_dir) if data_dir else Path(settings.REPO_ROOT) / "data"
        base.mkdir(parents=True, exist_ok=True)
        self.jobs_file = base / "jobs.json"
        self._lock = threading.Lock()
        self._jobs: list[dict] = self._load()

    def _load(self) -> list[dict]:
        if not self.jobs_file.is_file():
            return []
        try:
            raw = json.loads(self.jobs_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return raw
        except Exception:
            pass
        return []

    def _save(self) -> None:
        self.jobs_file.write_text(json.dumps(self._jobs, indent=2), encoding="utf-8")

    def list_jobs(self) -> list[dict]:
        with self._lock:
            return [dict(j) for j in self._jobs]

    def add_job(self, *, title: str, brief: str, due_ts: float, repeat: str = "", agent_type: str = "researcher") -> dict:
        from .proactive import normalize_repeat_rule

        clean_title = (title or "").strip()[:60]
        clean_brief = (brief or "").strip()[:4000]
        if not clean_title or not clean_brief:
            raise ValueError("Job title and brief are required.")
        norm_repeat = normalize_repeat_rule(repeat)
        job = {
            "id": f"job-{uuid.uuid4().hex[:6]}",
            "title": clean_title,
            "brief": clean_brief,
            "type": agent_type if agent_type in {"researcher", "maker", "organizer"} else "researcher",
            "due_ts": float(due_ts),
            "due_label": datetime.fromtimestamp(float(due_ts)).strftime("%b %d %I:%M %p").lstrip("0"),
            "repeat": norm_repeat,
            "paused": False,
            "runs": 0,
            "last_run_at": None,
            "last_agent_id": None,
            "created_at": time.time(),
        }
        with self._lock:
            self._jobs.append(job)
            self._save()
        return dict(job)

    def remove_job(self, job_id: str) -> bool:
        with self._lock:
            before = len(self._jobs)
            self._jobs = [j for j in self._jobs if j.get("id") != job_id]
            changed = len(self._jobs) != before
            if changed:
                self._save()
            return changed

    def toggle_pause(self, job_id: str, paused: bool | None = None) -> dict | None:
        with self._lock:
            for j in self._jobs:
                if j.get("id") == job_id:
                    j["paused"] = (not bool(j.get("paused"))) if paused is None else bool(paused)
                    self._save()
                    return dict(j)
        return None

    def run_due_jobs(self, *, now_ts: float | None = None, launch_workers: bool = True) -> list[dict]:
        from .proactive import compute_next_occurrence

        now = time.time() if now_ts is None else float(now_ts)
        due_list: list[dict] = []
        changed = False

        with self._lock:
            for j in self._jobs:
                due_ts = j.get("due_ts")
                if j.get("paused") or due_ts is None or float(due_ts) > now:
                    continue
                j["runs"] = int(j.get("runs") or 0) + 1
                j["last_run_at"] = now
                nxt = compute_next_occurrence(str(j.get("repeat") or ""), float(due_ts), now)
                if nxt is not None:
                    j["due_ts"] = nxt
                    j["due_label"] = datetime.fromtimestamp(nxt).strftime("%b %d %I:%M %p").lstrip("0")
                else:
                    j["due_ts"] = None
                    j["due_label"] = "Completed"
                due_list.append(dict(j))
                changed = True
            if changed:
                self._save()

        if launch_workers and due_list:
            mgr = get_background_agent_manager()
            for j in due_list:
                run = mgr.launch(title=j["title"], brief=j["brief"], agent_type=j.get("type", "researcher"))
                with self._lock:
                    for orig in self._jobs:
                        if orig.get("id") == j["id"]:
                            orig["last_agent_id"] = run["id"]
                            self._save()
                            break
        return due_list


def build_scrubbed_diagnostics() -> dict:
    """Build a safe, key-redacted JSON diagnostics snapshot for sharing or troubleshooting."""
    from .proactive import get_proactive_engine
    from .security import get_security_guardian
    from .views import get_assistant_service

    svc = get_assistant_service()
    guardian = get_security_guardian()
    pe = get_proactive_engine()
    skills = get_skill_library().list_skills()
    agents = get_background_agent_manager().list_runs()
    jobs = get_job_store().list_jobs()

    sec_state = guardian.get_status()
    llm_health = svc.provider.check_health(timeout=0.6) if hasattr(svc.provider, "check_health") else {}

    report = {
        "generated_at": datetime.now().isoformat(),
        "system": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "database": getattr(settings, "ACTIVE_DB_BACKEND", "sqlite"),
            "llm_provider": getattr(settings, "VORTEX_LLM_PROVIDER", "ollama"),
            "llm_health": llm_health,
            "stt_wake_model": getattr(settings, "VORTEX_WAKE_STT_MODEL", "tiny"),
            "stt_rescue_model": getattr(settings, "VORTEX_STT_MODEL", "small"),
        },
        "security": {
            "locked": sec_state.get("locked"),
            "presence_status": sec_state.get("presence_status"),
            "has_enrolled_face": sec_state.get("has_enrolled_face"),
            "continuous_guard_enabled": sec_state.get("config", {}).get("continuous_guard_enabled"),
            "liveness_mode": sec_state.get("config", {}).get("liveness_mode"),
            "absence_lock_seconds": sec_state.get("config", {}).get("absence_lock_seconds"),
        },
        "capabilities": {
            "skills_count": len(skills),
            "skills": [{"slug": s["slug"], "description": redact_secrets(s["description"])} for s in skills[:20]],
            "agents_count": len(agents),
            "jobs_count": len(jobs),
            "reminders_pending": len(pe.list_reminders(include_fired=False)),
            "focus": pe.get_focus_status(),
        },
    }
    return json.loads(redact_secrets(json.dumps(report)))


_skill_lib: SkillLibrary | None = None
_agent_mgr: BackgroundAgentManager | None = None
_job_store: ScheduledJobStore | None = None
_wf_lock = threading.Lock()


def get_skill_library() -> SkillLibrary:
    global _skill_lib
    if _skill_lib is None:
        with _wf_lock:
            if _skill_lib is None:
                _skill_lib = SkillLibrary()
    return _skill_lib


def get_background_agent_manager() -> BackgroundAgentManager:
    global _agent_mgr
    if _agent_mgr is None:
        with _wf_lock:
            if _agent_mgr is None:
                _agent_mgr = BackgroundAgentManager()
    return _agent_mgr


def get_job_store() -> ScheduledJobStore:
    global _job_store
    if _job_store is None:
        with _wf_lock:
            if _job_store is None:
                _job_store = ScheduledJobStore()
    return _job_store
