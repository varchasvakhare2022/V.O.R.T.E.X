from __future__ import annotations

import re

from .base import BaseTool, ToolResult
from ..proactive import get_proactive_engine, parse_reminder_request, parse_repeat_from_text
from ..workspace_features import get_background_agent_manager, get_job_store, get_skill_library


class WorkspaceAgentTool(BaseTool):
    """Unified tool for active distraction-policing focus mode, briefings, skills, background workers, and scheduled jobs."""

    name = "workspace_agent"

    def run(self, query: str) -> ToolResult:
        raw = " ".join((query or "").strip().split())
        low = raw.lower()

        # 1. Focus mode policing (stop / status / start)
        if any(tok in low for tok in ("stop focus", "end focus", "cancel focus", "pause focus")):
            res = get_proactive_engine().stop_focus_block()
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Stopped focus mode (drifts caught: {res['drifts']}).",
                data=[{"action": "focus_stop", "focus": res}],
            )

        if "focus status" in low:
            st = get_proactive_engine().get_focus_status()
            msg = (
                f"Focus active on '{st['task']}' with {st['minutes_remaining']} minutes remaining."
                if st["active"]
                else "No focus block is currently running."
            )
            return ToolResult(name=self.name, success=True, summary=msg, data=[{"action": "focus_status", "focus": st}])

        if any(tok in low for tok in ("focus mode", "deep focus", "focus session", "start focus")):
            mins = 25.0
            m_mins = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:min|mins|minute|minutes|m)\b", low)
            m_hrs = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:hr|hrs|hour|hours|h)\b", low)
            if m_mins:
                mins = float(m_mins.group(1))
            elif m_hrs:
                mins = float(m_hrs.group(1)) * 60.0
            task_match = re.search(r"\b(?:on|for)\s+(?!\d+\s*(?:min|hr|hour))(?P<task>.+)$", raw, re.IGNORECASE)
            task = task_match.group("task").strip(" .") if task_match else "Focused work"
            st = get_proactive_engine().start_focus_block(minutes=mins, task=task)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Started {st['minutes']}m distraction-policing focus mode for '{st['task']}'. I will nudge you if you linger on distractions.",
                data=[{"action": "focus_start", "focus": st}],
            )

        # 2. Daily Morning Briefing
        if any(tok in low for tok in ("morning brief", "daily brief", "briefing", "what's on today", "whats on today")):
            brief = get_proactive_engine().build_daily_briefing()
            return ToolResult(name=self.name, success=True, summary=brief["summary"], data=[{"action": "daily_briefing", **brief}])

        # 3. Snooze active reminder
        if "snooze" in low:
            m = re.search(r"\b(\d+)\s*(?:min|mins|minute|minutes|m)\b", low)
            mins = float(m.group(1)) if m else 10.0
            pe = get_proactive_engine()
            reminders = pe.list_reminders(include_fired=True)
            target = next((r for r in reversed(reminders) if r.fired), None) or (reminders[0] if reminders else None)
            if target:
                updated = pe.snooze_reminder(target.id, minutes=mins)
                if updated:
                    return ToolResult(
                        name=self.name,
                        success=True,
                        summary=f"Snoozed '{updated.text}' by {int(mins)} minutes (now due at {updated.due_label}).",
                        data=[{"action": "snooze_reminder", "reminder": updated.to_dict()}],
                    )
            return ToolResult(name=self.name, success=False, summary="No active reminder found to snooze.")

        # 4. Skills (SKILL.md library)
        if any(tok in low for tok in ("list skill", "show skill", "my skills", "available skills")):
            skills = get_skill_library().list_skills()
            summary = (
                f"You have {len(skills)} saved skills: " + ", ".join(s["name"] for s in skills[:6])
                if skills
                else "No custom skills saved yet. Say 'save skill <name>: <steps>' to teach me one."
            )
            return ToolResult(name=self.name, success=True, summary=summary, data=[{"action": "list_skills", "skills": skills}])

        if any(tok in low for tok in ("save skill", "create skill", "learn skill", "remember how to")):
            body = re.sub(r"^(?:save|create|learn)\s+skill\s*[:\-]?\s*|^remember how to\s+", "", raw, flags=re.IGNORECASE).strip()
            if ":" in body:
                name_part, steps_part = body.split(":", 1)
            else:
                name_part = " ".join(body.split()[:4])
                steps_part = body
            saved = get_skill_library().save_skill(name=name_part.strip(), description=steps_part.strip()[:120], steps=steps_part.strip())
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Saved reusable skill '{saved['name']}' to SKILL.md.",
                data=[{"action": "save_skill", "skill": saved}],
            )

        # 5. Scheduled Autonomous Routines ("every weekday at 8 ...")
        if any(tok in low for tok in ("list jobs", "list routines", "scheduled jobs", "show routines")):
            jobs = get_job_store().list_jobs()
            summary = (
                f"Found {len(jobs)} scheduled routines: " + ", ".join(f"{j['title']} ({j['repeat'] or j['due_label']})" for j in jobs[:5])
                if jobs
                else "No scheduled routines yet."
            )
            return ToolResult(name=self.name, success=True, summary=summary, data=[{"action": "list_jobs", "jobs": jobs}])

        if any(tok in low for tok in ("schedule job", "schedule routine", "every day at", "every weekday at")):
            parsed = parse_reminder_request(raw)
            repeat = parse_repeat_from_text(raw) or "daily"
            title = re.sub(r"^schedule\s+(?:a\s+)?(?:job|routine)\s*", "", raw, flags=re.IGNORECASE).strip()[:50] or "Scheduled Routine"
            due_ts = parsed[1] if parsed else (__import__("time").time() + 3600.0)
            job = get_job_store().add_job(title=title, brief=raw, due_ts=due_ts, repeat=repeat)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Scheduled routine '{job['title']}' ({job['repeat']}, next run {job['due_label']}).",
                data=[{"action": "add_job", "job": job}],
            )

        # 6. Background Agents ("send background agent to ...")
        if any(tok in low for tok in ("background agent", "send an agent", "launch agent", "spawn agent", "in the background")):
            brief = re.sub(
                r"^(?:send|launch|start|spawn|run)\s+(?:an?\s+)?(?:background\s+)?agent\s+(?:to\s+|for\s+)?",
                "",
                raw,
                flags=re.IGNORECASE,
            ).strip() or raw
            title = " ".join(brief.split()[:5]).strip(" .")
            agent_type = "maker" if any(k in low for k in ("build", "write", "create", "make", "code")) else "researcher"
            run = get_background_agent_manager().launch(title=title, brief=brief, agent_type=agent_type)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Launched {agent_type} background agent '{run['title']}' (ID {run['id']}). You can keep chatting while it works.",
                data=[{"action": "launch_agent", "agent": run}],
            )

        return ToolResult(
            name=self.name,
            success=False,
            summary="No workspace agent action matched.",
        )
