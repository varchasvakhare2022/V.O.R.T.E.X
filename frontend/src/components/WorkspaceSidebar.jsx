import { useState } from "react";
import { Bookmark, Plus, Search, Trash2 } from "lucide-react";
import { formatRelativeTime } from "@/lib/utils";

export default function WorkspaceSidebar({
  open,
  sessions,
  activeSessionId,
  searchQuery,
  notes,
  onSearchChange,
  onCreateSession,
  onSelectSession,
  onDeleteSession,
  onClearRecentSessions,
  onAddNote,
  onDeleteNote,
  onUsePrompt,
}) {
  const [noteInput, setNoteInput] = useState("");
  const [savingNote, setSavingNote] = useState(false);

  if (!open) return null;

  const pinnedSessions = sessions.filter((s) => s.pinned);
  const recentSessions = sessions.filter((s) => !s.pinned);

  const handleSaveNote = async (event) => {
    event.preventDefault();
    const trimmed = noteInput.trim();
    if (!trimmed || savingNote) return;
    setSavingNote(true);
    try {
      await onAddNote(trimmed);
      setNoteInput("");
    } finally {
      setSavingNote(false);
    }
  };

  const renderSessionRow = (session) => {
    const active = session.id === activeSessionId;
    return (
      <div
        key={session.id}
        className={`group relative flex items-center gap-2 rounded-xl border px-3 py-2 transition-all duration-200 ${
          active
            ? "border-cyan-400/45 bg-cyan-400/[0.12] text-white shadow-[0_6px_22px_rgba(34,211,238,0.12)]"
            : "border-white/5 bg-white/[0.02] text-slate-300 hover:translate-x-0.5 hover:border-white/15 hover:bg-white/[0.05]"
        }`}
      >
        {active ? (
          <span className="absolute bottom-2 left-0 top-2 w-[3px] rounded-full bg-cyan-300 shadow-[0_0_10px_#22d3ee]" />
        ) : null}
        <button
          type="button"
          onClick={() => onSelectSession(session.id)}
          className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-slate-950/70 text-sm">
            {session.icon}
          </span>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium">{session.title}</div>
            <div className="truncate text-[11px] text-slate-400">
              {session.pinned ? "Core workspace" : formatRelativeTime(session.updatedAt)}
            </div>
          </div>
        </button>

        {!session.pinned ? (
          <button
            type="button"
            onClick={() => onDeleteSession(session.id)}
            title="Delete thread"
            className="rounded-lg p-1 text-slate-500 opacity-0 transition hover:bg-rose-500/15 hover:text-rose-300 group-hover:opacity-100"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
    );
  };

  return (
    <aside className="flex h-full w-[284px] shrink-0 flex-col border-r border-white/10 bg-slate-950/65 p-4 backdrop-blur-xl">
      <div className="mb-3 flex items-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2.5">
        <Search className="h-4 w-4 text-slate-400" />
        <input
          value={searchQuery}
          onChange={(event) => onSearchChange(event.target.value)}
          placeholder="Search messages..."
          className="w-full bg-transparent text-sm text-slate-100 outline-none placeholder:text-slate-500"
        />
      </div>

      <button
        type="button"
        onClick={onCreateSession}
        className="mb-4 inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-400 to-sky-400 px-4 py-2.5 text-sm font-semibold text-slate-950 shadow-[0_0_24px_rgba(34,211,238,0.2)] transition hover:brightness-110"
      >
        <Plus className="h-4 w-4" />
        New Thread
      </button>

      <div className="min-h-0 flex-1 overflow-y-auto pr-1">
        <div className="mb-2 px-1 text-[11px] uppercase tracking-[0.18em] text-slate-400">
          Workspaces
        </div>
        <div className="space-y-1.5">{pinnedSessions.map(renderSessionRow)}</div>

        {recentSessions.length > 0 ? (
          <div className="mt-4">
            <div className="mb-2 flex items-center justify-between px-1 text-[11px] uppercase tracking-[0.18em] text-slate-400">
              <span>Recent Threads ({recentSessions.length})</span>
              <button
                type="button"
                onClick={onClearRecentSessions}
                className="text-[10px] text-slate-500 hover:text-rose-300"
              >
                Clear
              </button>
            </div>
            <div className="space-y-1.5">{recentSessions.map(renderSessionRow)}</div>
          </div>
        ) : null}
      </div>

      {/* Persistent Memory Bank */}
      <div className="mt-4 border-t border-white/10 pt-3">
        <div className="mb-2 flex items-center justify-between px-1 text-[11px] uppercase tracking-[0.18em] text-cyan-200/80">
          <span className="inline-flex items-center gap-1.5">
            <Bookmark className="h-3.5 w-3.5" />
            Memory Notes
          </span>
          <span>{notes.length}</span>
        </div>

        <form onSubmit={handleSaveNote} className="mb-2 flex gap-1.5">
          <input
            value={noteInput}
            onChange={(event) => setNoteInput(event.target.value)}
            placeholder="Quick memory note..."
            className="min-w-0 flex-1 rounded-lg border border-white/10 bg-slate-950/70 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-cyan-400/40"
          />
          <button
            type="submit"
            disabled={!noteInput.trim() || savingNote}
            className="rounded-lg border border-cyan-400/35 bg-cyan-400/15 px-2.5 py-1.5 text-xs font-medium text-cyan-100 hover:bg-cyan-400/25 disabled:opacity-40"
          >
            Save
          </button>
        </form>

        <div className="max-h-36 space-y-1.5 overflow-y-auto pr-1">
          {notes.length === 0 ? (
            <p className="px-1 text-xs text-slate-500">No notes stored yet.</p>
          ) : (
            notes.slice(0, 8).map((note) => (
              <div
                key={note.id}
                className="group flex items-start justify-between gap-2 rounded-lg border border-white/6 bg-white/[0.02] px-2.5 py-1.5 text-xs text-slate-300"
              >
                <button
                  type="button"
                  onClick={() => onUsePrompt(`Using my saved note "${note.text}", help me with this:`)}
                  className="min-w-0 flex-1 text-left leading-4 hover:text-cyan-200"
                  title="Click to reference in chat"
                >
                  {note.text}
                </button>
                <button
                  type="button"
                  onClick={() => onDeleteNote(note.id)}
                  className="shrink-0 text-slate-500 opacity-0 transition hover:text-rose-300 group-hover:opacity-100"
                  title="Delete note"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </aside>
  );
}
