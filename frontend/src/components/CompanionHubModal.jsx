import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bot,
  CalendarClock,
  Check,
  Download,
  ExternalLink,
  Flame,
  FolderOpen,
  GraduationCap,
  Play,
  Plus,
  Sparkles,
  Square,
  Timer,
  Trash2,
  X,
} from "lucide-react";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";
import {
  createScheduledJob,
  deleteScheduledJob,
  deleteSkill,
  deleteLearnedProcedure,
  exportScrubbedDiagnostics,
  fetchBackgroundAgents,
  fetchDailyBriefing,
  fetchFocusStatus,
  fetchLearnedProcedures,
  fetchScheduledJobs,
  fetchSkills,
  launchBackgroundAgent,
  openAgentArtifact,
  saveSkill,
  startFocusMode,
  stopFocusMode,
  toggleScheduledJob,
} from "@/services/chatService";

const LOOK_OPTIONS = [
  { id: "jarvis", label: "JARVIS", desc: "Rippling 3D LED sphere & reticle" },
  { id: "roamie", label: "Roamie", desc: "Expressive LED pixel companion" },
  { id: "glayos", label: "GlayOS", desc: "Single-optic scanning prism" },
  { id: "ultren", label: "Ultren", desc: "Dual-visor armored core" },
];

const TABS = [
  { id: "looks", label: "Looks", icon: Sparkles },
  { id: "focus", label: "Focus & Brief", icon: Timer },
  { id: "skills", label: "Skills", icon: Flame },
  { id: "learned", label: "Learned", icon: GraduationCap },
  { id: "agents", label: "Agents", icon: Bot },
  { id: "jobs", label: "Routines", icon: CalendarClock },
  { id: "diag", label: "Diagnostics", icon: Activity },
];

export default function CompanionHubModal({
  open,
  onClose,
  companionLook,
  setCompanionLook,
  onRunPrompt,
  onStartSnip,
}) {
  const [tab, setTab] = useState("looks");
  const [focusState, setFocusState] = useState(null);
  const [focusTask, setFocusTask] = useState("Deep work session");
  const [focusMins, setFocusMins] = useState(25);
  const [briefing, setBriefing] = useState(null);
  const [skills, setSkills] = useState([]);
  const [skillName, setSkillName] = useState("");
  const [skillDesc, setSkillDesc] = useState("");
  const [skillSteps, setSkillSteps] = useState("");
  const [agents, setAgents] = useState([]);
  const [agentTitle, setAgentTitle] = useState("");
  const [agentBrief, setAgentBrief] = useState("");
  const [jobs, setJobs] = useState([]);
  const [jobTitle, setJobTitle] = useState("");
  const [jobBrief, setJobBrief] = useState("");
  const [jobRepeat, setJobRepeat] = useState("daily");
  const [diagText, setDiagText] = useState("");
  const [procedures, setProcedures] = useState([]);
  const [notice, setNotice] = useState("");

  const loadAll = useCallback(async () => {
    try {
      const [f, b, sk, pr, ag, jb] = await Promise.all([
        fetchFocusStatus().catch(() => null),
        fetchDailyBriefing().catch(() => null),
        fetchSkills().catch(() => []),
        fetchLearnedProcedures().catch(() => []),
        fetchBackgroundAgents().catch(() => []),
        fetchScheduledJobs().catch(() => []),
      ]);
      if (f) setFocusState(f);
      if (b) setBriefing(b);
      setSkills(sk);
      setProcedures(pr);
      setAgents(ag);
      setJobs(jb);
    } catch {
      // Ignore transient errors while backend initializes
    }
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    loadAll();
    const onKey = (e) => {
      if (e.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, loadAll, onClose]);

  if (!open) return null;

  const handleExportDiag = async () => {
    const data = await exportScrubbedDiagnostics();
    const text = JSON.stringify(data, null, 2);
    setDiagText(text);
    const blob = new Blob([text], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `vortex-diagnostics-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
    setNotice("Exported scrubbed diagnostics report.");
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div className="px px-panel crt-on flex h-[82vh] w-full max-w-4xl flex-col overflow-hidden p-[2px] shadow-[0_24px_70px_rgba(0,0,0,0.8)]">
        <div className="flex h-full flex-col bg-[#051214]">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-dashed border-[#1d4a48] px-5 py-3.5">
            <div className="flex items-center gap-2.5">
              <span className="px-led on" />
              <h2 className="font-display text-base font-black uppercase tracking-[0.12em] text-[#78ffe2]">
                VORTEX Abilities &amp; Companion Hub
              </h2>
            </div>
            <div className="flex items-center gap-2">
              {onStartSnip ? (
                <button
                  type="button"
                  onClick={() => {
                    onClose?.();
                    onStartSnip();
                  }}
                  className="px px-sm px-btn px-btn-active px-2.5 py-1 text-[10.5px]"
                >
                  Circle-to-Ask (Ctrl+Shift+A)
                </button>
              ) : null}
              <button type="button" onClick={onClose} className="px px-sm px-btn p-1.5 text-[#8ab8b0]">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {notice ? (
            <div className="border-b border-dashed border-[#12302e] bg-[#0a2a28] px-5 py-1.5 text-[11px] text-[#78ffe2]">
              {notice}
            </div>
          ) : null}

          <div className="grid min-h-0 flex-1 grid-cols-[175px_1fr]">
            {/* Left Tab Rail */}
            <nav className="flex flex-col gap-1 border-r border-dashed border-[#1d4a48] p-3">
              {TABS.map((t) => {
                const Icon = t.icon;
                const active = tab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setTab(t.id)}
                    className={`px px-sm px-btn flex items-center gap-2 px-3 py-2 text-left text-[11px] ${
                      active ? "px-btn-active" : "text-[#b4d8d1]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0" />
                    <span>{t.label}</span>
                  </button>
                );
              })}
            </nav>

            {/* Tab Content */}
            <div className="min-h-0 overflow-y-auto p-5">
              {tab === "looks" ? (
                <div className="space-y-4">
                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">Companion Core Look</h3>
                    <p className="mt-1 text-xs text-[#8ab8b0]">
                      Switch your animated 60fps LED companion across the workspace and Floating Desktop Orb.
                    </p>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {LOOK_OPTIONS.map((opt) => {
                      const active = companionLook === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => {
                            setCompanionLook(opt.id);
                            setNotice(`Switched companion look to ${opt.label}.`);
                          }}
                          className={`px px-card px-card-interactive flex items-center gap-3 p-3.5 text-left ${
                            active ? "px-btn-active" : ""
                          }`}
                        >
                          <VortexCoreCanvas look={opt.id} state="standby" size={64} interactive={false} />
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.08em] text-[#e8fffa]">
                              <span>{opt.label}</span>
                              {active ? <Check className="h-3.5 w-3.5 text-[#78ffe2]" /> : null}
                            </div>
                            <p className="mt-1 text-[11px] text-[#8ab8b0]">{opt.desc}</p>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {tab === "focus" ? (
                <div className="space-y-5">
                  <div className="px px-card-hot p-4">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">
                        Distraction-Policing Focus Mode
                      </h3>
                      <span className="text-[11px] text-[#b4d8d1]">
                        {focusState?.active
                          ? `ACTIVE · ${focusState.minutes_remaining}m left (${focusState.drifts} drifts)`
                          : "IDLE"}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-[#8ab8b0]">
                      Monitors foreground window every 15s and playfully nudges you if you linger on YouTube, Reddit, X, Steam, or games.
                    </p>
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <input
                        value={focusTask}
                        onChange={(e) => setFocusTask(e.target.value)}
                        placeholder="Focus task..."
                        className="border border-[#1d4a48] bg-[#030d0f] px-3 py-1.5 text-xs text-[#e8fffa] outline-none"
                      />
                      <input
                        type="number"
                        min={5}
                        max={240}
                        value={focusMins}
                        onChange={(e) => setFocusMins(Number(e.target.value) || 25)}
                        className="w-20 border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none"
                      />
                      {!focusState?.active ? (
                        <button
                          type="button"
                          onClick={async () => {
                            const res = await startFocusMode({ task: focusTask, minutes: focusMins });
                            setFocusState(res);
                            setNotice(`Started ${res.minutes}m focus block.`);
                          }}
                          className="px px-sm px-btn px-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-[11px]"
                        >
                          <Play className="h-3 w-3" /> Start Focus
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={async () => {
                            const res = await stopFocusMode();
                            setFocusState(res);
                            setNotice("Focus block stopped.");
                          }}
                          className="px px-sm px-btn px-btn-danger inline-flex items-center gap-1.5 px-3 py-1.5 text-[11px]"
                        >
                          <Square className="h-3 w-3" /> Stop Focus
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="px px-card p-4">
                    <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">Daily Morning Briefing</h3>
                    <p className="mt-2 whitespace-pre-wrap text-xs leading-5 text-[#dcfff6]">
                      {briefing?.summary || "Loading daily briefing..."}
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        onClose?.();
                        onRunPrompt?.("Give me my morning briefing");
                      }}
                      className="px px-sm px-btn mt-3 px-3 py-1.5 text-[11px] text-[#78ffe2]"
                    >
                      Speak Briefing in Chat
                    </button>
                  </div>
                </div>
              ) : null}

              {tab === "skills" ? (
                <div className="space-y-4">
                  <div className="px px-card p-3.5">
                    <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">Teach Reusable SKILL.md</h3>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2">
                      <input
                        value={skillName}
                        onChange={(e) => setSkillName(e.target.value)}
                        placeholder="Skill name (e.g. Deploy App)"
                        className="border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none"
                      />
                      <input
                        value={skillDesc}
                        onChange={(e) => setSkillDesc(e.target.value)}
                        placeholder="Short description..."
                        className="border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none"
                      />
                    </div>
                    <textarea
                      rows={2}
                      value={skillSteps}
                      onChange={(e) => setSkillSteps(e.target.value)}
                      placeholder="Step-by-step instructions..."
                      className="mt-2 w-full border border-[#1d4a48] bg-[#030d0f] p-2.5 text-xs text-[#e8fffa] outline-none"
                    />
                    <button
                      type="button"
                      disabled={!skillName.trim() || !skillSteps.trim()}
                      onClick={async () => {
                        await saveSkill({ name: skillName, description: skillDesc || skillName, steps: skillSteps });
                        setSkillName("");
                        setSkillDesc("");
                        setSkillSteps("");
                        setNotice("Saved reusable SKILL.md procedure.");
                        loadAll();
                      }}
                      className="px px-sm px-btn px-btn-primary mt-2 inline-flex items-center gap-1.5 px-3 py-1.5 text-[11px]"
                    >
                      <Plus className="h-3 w-3" /> Save Skill
                    </button>
                  </div>

                  <div className="space-y-2">
                    {skills.length === 0 ? (
                      <p className="text-xs text-[#8ab8b0]">No saved skills yet.</p>
                    ) : (
                      skills.map((sk) => (
                        <div key={sk.slug} className="px px-card flex items-start justify-between gap-3 p-3">
                          <div className="min-w-0">
                            <div className="text-xs font-bold text-[#78ffe2]">{sk.name}</div>
                            <p className="text-[11px] text-[#b4d8d1]">{sk.description}</p>
                          </div>
                          <button
                            type="button"
                            onClick={async () => {
                              await deleteSkill(sk.slug);
                              loadAll();
                            }}
                            className="text-[#8ab8b0] hover:text-[#ffb4a8]"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              ) : null}

              {tab === "agents" ? (
                <div className="space-y-4">
                  <div className="px px-card p-3.5">
                    <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">
                      Launch Background Worker Agent
                    </h3>
                    <div className="mt-2 flex flex-col gap-2 sm:flex-row">
                      <input
                        value={agentTitle}
                        onChange={(e) => setAgentTitle(e.target.value)}
                        placeholder="Short task title..."
                        className="border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none sm:w-48"
                      />
                      <input
                        value={agentBrief}
                        onChange={(e) => setAgentBrief(e.target.value)}
                        placeholder="What should the agent research or build in the background?"
                        className="flex-1 border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none"
                      />
                      <button
                        type="button"
                        disabled={!agentBrief.trim()}
                        onClick={async () => {
                          await launchBackgroundAgent({ title: agentTitle || agentBrief.slice(0, 40), brief: agentBrief });
                          setAgentTitle("");
                          setAgentBrief("");
                          setNotice("Background agent launched in isolated workspace folder.");
                          loadAll();
                        }}
                        className="px px-sm px-btn px-btn-primary px-3 py-1.5 text-[11px]"
                      >
                        Run Agent
                      </button>
                    </div>
                  </div>

                  <div className="space-y-2">
                    {agents.map((ag) => (
                      <div key={ag.id} className="px px-card p-3">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold text-[#e8fffa]">
                            {ag.title} <span className="text-[10px] text-[#78ffe2]">({ag.state})</span>
                          </span>
                          <button
                            type="button"
                            onClick={() => openAgentArtifact(ag.folder)}
                            className="inline-flex items-center gap-1 text-[10.5px] text-[#78ffe2] hover:underline"
                          >
                            <FolderOpen className="h-3 w-3" /> Open Folder
                          </button>
                        </div>
                        {ag.outcome ? <p className="mt-1 text-[11px] text-[#b4d8d1]">{ag.outcome}</p> : null}
                        {(ag.files || []).length > 0 ? (
                          <div className="mt-2 flex flex-wrap gap-1.5">
                            {ag.files.map((f) => (
                              <button
                                key={f.path}
                                type="button"
                                onClick={() => openAgentArtifact(f.path)}
                                className="px px-sm px-btn inline-flex items-center gap-1 px-2 py-1 text-[10px] text-[#78ffe2]"
                              >
                                <ExternalLink className="h-2.5 w-2.5" />
                                {f.name}
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              {tab === "jobs" ? (
                <div className="space-y-4">
                  <div className="px px-card p-3.5">
                    <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">
                      Autonomous Scheduled Routines
                    </h3>
                    <div className="mt-2 grid gap-2 sm:grid-cols-3">
                      <input
                        value={jobTitle}
                        onChange={(e) => setJobTitle(e.target.value)}
                        placeholder="Title (e.g. Tech Brief)"
                        className="border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none"
                      />
                      <select
                        value={jobRepeat}
                        onChange={(e) => setJobRepeat(e.target.value)}
                        className="border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none"
                      >
                        <option value="daily">Daily</option>
                        <option value="weekdays">Weekdays</option>
                        <option value="weekly">Weekly</option>
                        <option value="every 2 hours">Every 2 Hours</option>
                      </select>
                      <button
                        type="button"
                        disabled={!jobTitle.trim() || !jobBrief.trim()}
                        onClick={async () => {
                          await createScheduledJob({ title: jobTitle, brief: jobBrief, repeat: jobRepeat });
                          setJobTitle("");
                          setJobBrief("");
                          setNotice("Scheduled recurring routine.");
                          loadAll();
                        }}
                        className="px px-sm px-btn px-btn-primary px-3 py-1.5 text-[11px]"
                      >
                        Add Routine
                      </button>
                    </div>
                    <input
                      value={jobBrief}
                      onChange={(e) => setJobBrief(e.target.value)}
                      placeholder="Brief for the background worker each time it runs..."
                      className="mt-2 w-full border border-[#1d4a48] bg-[#030d0f] px-2.5 py-1.5 text-xs text-[#e8fffa] outline-none"
                    />
                  </div>

                  <div className="space-y-2">
                    {jobs.map((j) => (
                      <div key={j.id} className="px px-card flex items-center justify-between gap-2 p-3 text-xs">
                        <div>
                          <div className="font-bold text-[#78ffe2]">
                            {j.title} · <span className="text-[#e8fffa]">{j.repeat || "one-off"}</span>
                          </div>
                          <div className="text-[11px] text-[#8ab8b0]">
                            Next: {j.due_label} · Runs: {j.runs} {j.paused ? "· PAUSED" : ""}
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={async () => {
                              await toggleScheduledJob(j.id);
                              loadAll();
                            }}
                            className="px px-sm px-btn px-2 py-1 text-[10px]"
                          >
                            {j.paused ? "Resume" : "Pause"}
                          </button>
                          <button
                            type="button"
                            onClick={async () => {
                              await deleteScheduledJob(j.id);
                              loadAll();
                            }}
                            className="text-[#8ab8b0] hover:text-[#ffb4a8]"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              {tab === "learned" ? (
                <div className="space-y-4">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">
                        Self-Learned UI Playbooks ({procedures.length})
                      </h3>
                      <p className="mt-0.5 text-[11px] text-[#8ab8b0]">
                        Procedures VORTEX discovered on screen or learned from your clicks and explanations.
                      </p>
                    </div>
                  </div>
                  {procedures.length === 0 ? (
                    <div className="px px-card p-4 text-xs text-[#8ab8b0]">
                      No learned screen playbooks yet. Ask VORTEX to perform a screen click or send action, and it will learn automatically as you use it.
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {procedures.map((proc) => (
                        <div key={proc.id} className="px px-card p-3 text-xs">
                          <div className="flex items-center justify-between gap-2">
                            <div className="font-bold text-[#78ffe2]">
                              {proc.app || "Any App"} · <span className="text-[#e8fffa]">{proc.trigger || proc.goal}</span>
                            </div>
                            <div className="flex items-center gap-2">
                              <span className="text-[10px] text-[#8ab8b0]">
                                {proc.source || "user_taught"} · {proc.success_count ?? proc.hits ?? 1}x
                              </span>
                              <button
                                type="button"
                                onClick={async () => {
                                  await deleteLearnedProcedure(proc.id);
                                  setNotice(`Removed learned procedure "${proc.trigger || proc.goal}".`);
                                  loadAll();
                                }}
                                className="text-[#8ab8b0] hover:text-[#ffb4a8]"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>
                          {Array.isArray(proc.steps) && proc.steps.length > 0 ? (
                            <div className="mt-1.5 flex flex-wrap gap-1.5 text-[10.5px] text-[#b4d8d1]">
                              {proc.steps.map((st, sIdx) => (
                                <span
                                  key={sIdx}
                                  className="border border-[#1d4a48] bg-[#030d0f] px-2 py-0.5"
                                >
                                  {st.type === "hotkey" || st.type === "key"
                                    ? `keys: ${Array.isArray(st.keys) ? st.keys.join("+") : st.keys}`
                                    : st.type === "type" || st.type === "type_text"
                                      ? `type: "${st.text || "{message}"}"`
                                      : `click: ${st.name || st.fallback_ocr || st.target_label || "point"}`}
                                </span>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ) : null}

              {tab === "diag" ? (
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#78ffe2]">
                        Scrubbed Diagnostics Report
                      </h3>
                      <p className="text-[11px] text-[#8ab8b0]">
                        Redacts keys/tokens cleanly and packages system, Ollama, security, and skill metrics.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={handleExportDiag}
                      className="px px-sm px-btn px-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-[11px]"
                    >
                      <Download className="h-3.5 w-3.5" /> Export JSON
                    </button>
                  </div>
                  {diagText ? (
                    <pre className="max-h-72 overflow-auto border border-dashed border-[#1d4a48] bg-[#030d0f] p-3 text-[10.5px] text-[#b4d8d1]">
                      {diagText}
                    </pre>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
