import { useEffect, useState } from "react";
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
  const [armClear, setArmClear] = useState(false);

  useEffect(() => {
    if (!armClear) return undefined;
    const t = setTimeout(() => setArmClear(false), 4000);
    return () => clearTimeout(t);
  }, [armClear]);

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
        style={
          active
            ? { "--bc": "#78ffe2", "--fill": "#0a2a28" }
            : { "--bc": "transparent", "--fill": "transparent" }
        }
        className={`px group flex items-center gap-2 px-2.5 py-2 transition ${
          active
            ? "text-[#78ffe2]"
            : "text-[#b4d8d1] hover:bg-[#78ffe2]/[0.05] hover:text-[#e8fffa]"
        }`}
      >
        <button
          type="button"
          onClick={() => onSelectSession(session.id)}
          className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
        >
          <span className={`px-led ${active ? "on" : ""}`} />
          <div className="min-w-0 flex-1">
            <div className={`truncate text-xs ${active ? "font-bold" : "font-medium"}`}>
              {session.title}
            </div>
            <div className="truncate text-[10px] text-[#8ab8b0]">
              {session.pinned ? "Core workspace" : formatRelativeTime(session.updatedAt)}
            </div>
          </div>
        </button>

        {!session.pinned ? (
          <button
            type="button"
            onClick={() => onDeleteSession(session.id)}
            title="Delete thread"
            className="p-1 text-[#8ab8b0] opacity-0 transition hover:text-[#ffb4a8] group-hover:opacity-100"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
    );
  };

  return (
    <aside className="flex h-full w-[272px] shrink-0 flex-col border-r border-dashed border-[#1d4a48] bg-[#051214]/95 p-3.5">
      <div
        style={{ "--bc": "#1d4a48", "--fill": "#030d0f" }}
        className="px mb-3 flex items-center gap-2 px-3 py-2"
      >
        <Search className="h-3.5 w-3.5 text-[#8ab8b0]" />
        <input
          value={searchQuery}
          onChange={(event) => onSearchChange(event.target.value)}
          placeholder="Search transcript..."
          className="w-full bg-transparent text-xs text-[#e8fffa] outline-none placeholder:text-[#8ab8b0]"
        />
      </div>

      <button
        type="button"
        onClick={onCreateSession}
        className="px px-btn px-btn-primary mb-4 inline-flex items-center justify-center gap-2 px-4 py-2 text-xs"
      >
        <Plus className="h-3.5 w-3.5" />
        New Thread
      </button>

      <div className="min-h-0 flex-1 overflow-y-auto pr-1">
        <div className="mb-1.5 px-1 text-[10px] font-bold uppercase tracking-[0.14em] text-[#8ab8b0]">
          Workspaces
        </div>
        <div className="space-y-1">{pinnedSessions.map(renderSessionRow)}</div>

        {recentSessions.length > 0 ? (
          <div className="mt-4 border-t border-dashed border-[#1d4a48] pt-3">
            <div className="mb-1.5 flex items-center justify-between px-1 text-[10px] font-bold uppercase tracking-[0.14em] text-[#8ab8b0]">
              <span>Recent ({recentSessions.length})</span>
              <button
                type="button"
                onClick={() => {
                  if (armClear) {
                    setArmClear(false);
                    onClearRecentSessions();
                  } else {
                    setArmClear(true);
                  }
                }}
                className={
                  armClear
                    ? "bg-[#ffb4a8] px-1.5 py-0.5 text-[10px] font-bold text-[#032722]"
                    : "text-[10px] text-[#8ab8b0] hover:text-[#ffb4a8]"
                }
              >
                {armClear ? "Confirm" : "Clear"}
              </button>
            </div>
            <div className="space-y-1">{recentSessions.map(renderSessionRow)}</div>
          </div>
        ) : null}
      </div>

      {/* Persistent Memory Bank */}
      <div className="mt-3 border-t border-dashed border-[#1d4a48] pt-3">
        <div className="mb-2 flex items-center justify-between px-1 text-[10px] font-bold uppercase tracking-[0.14em] text-[#b4d8d1]">
          <span className="inline-flex items-center gap-1.5">
            <Bookmark className="h-3 w-3 text-[#78ffe2]" />
            Memory Notes
          </span>
          <span className="text-[#8ab8b0]">{notes.length}</span>
        </div>

        <form onSubmit={handleSaveNote} className="mb-2 flex gap-1.5">
          <div
            style={{ "--bc": "#1d4a48", "--fill": "#030d0f" }}
            className="px flex min-w-0 flex-1 items-center px-2.5 py-1.5"
          >
            <input
              value={noteInput}
              onChange={(event) => setNoteInput(event.target.value)}
              placeholder="Quick note..."
              className="w-full bg-transparent text-xs text-[#e8fffa] outline-none placeholder:text-[#8ab8b0]"
            />
          </div>
          <button
            type="submit"
            disabled={!noteInput.trim() || savingNote}
            className="px px-btn px-2.5 py-1.5 text-[11px] text-[#78ffe2]"
          >
            Save
          </button>
        </form>

        <div className="max-h-36 space-y-0 overflow-y-auto pr-1">
          {notes.length === 0 ? (
            <p className="px-1 py-1 text-[11px] text-[#8ab8b0]">No notes stored yet.</p>
          ) : (
            notes.slice(0, 8).map((note) => (
              <div
                key={note.id}
                className="group flex items-start justify-between gap-2 border-b border-dashed border-[#12302e] py-1.5 text-[11.5px] text-[#b4d8d1] last:border-b-0"
              >
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 bg-[#1e3f3d] group-hover:bg-[#78ffe2]" />
                <button
                  type="button"
                  onClick={() => onUsePrompt(`Using my saved note "${note.text}", help me with this:`)}
                  className="min-w-0 flex-1 text-left leading-4 hover:text-[#78ffe2]"
                  title="Click to use in command"
                >
                  {note.text}
                </button>
                <button
                  type="button"
                  onClick={() => onDeleteNote(note.id)}
                  className="shrink-0 text-[#8ab8b0] opacity-0 transition hover:text-[#ffb4a8] group-hover:opacity-100"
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
