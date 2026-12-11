import { useState } from "react";
import { Bookmark, Cpu, Eye, FolderOpen, Radio, Search, Sparkles, Terminal, Trash2, X } from "lucide-react";

const ENVIRONMENT_DIRECTIVES = [
  { label: "Open Chrome", prompt: "Open Chrome", icon: FolderOpen },
  { label: "Inspect Screen", prompt: "What's on my screen right now?", icon: Eye },
  { label: "Focus Mode", prompt: "Start focus mode", icon: Radio },
  { label: "List Open Windows", prompt: "List open windows", icon: Terminal },
];

export default function WorkspaceSidebar({
  open,
  searchQuery,
  notes,
  messageCount = 0,
  connectionLabel = "API online",
  onSearchChange,
  onAddNote,
  onDeleteNote,
  onUsePrompt,
  onRunPrompt,
}) {
  const [noteInput, setNoteInput] = useState("");
  const [savingNote, setSavingNote] = useState(false);

  if (!open) return null;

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

  return (
    <aside className="flex h-full w-[272px] shrink-0 flex-col border-r border-dashed border-[#1d4a48] bg-[#051214]/95 p-3.5">
      {/* Unified Transcript Search */}
      <div
        style={{ "--bc": "#1d4a48", "--fill": "#030d0f" }}
        className="px mb-3.5 flex items-center gap-2 px-3 py-2"
      >
        <Search className="h-3.5 w-3.5 shrink-0 text-[#8ab8b0]" />
        <input
          value={searchQuery}
          onChange={(event) => onSearchChange(event.target.value)}
          placeholder="Search conversation..."
          className="w-full bg-transparent text-xs text-[#e8fffa] outline-none placeholder:text-[#8ab8b0]"
        />
        {searchQuery ? (
          <button
            type="button"
            onClick={() => onSearchChange("")}
            className="text-[#8ab8b0] hover:text-[#78ffe2]"
            title="Clear search"
          >
            <X className="h-3 w-3" />
          </button>
        ) : null}
      </div>

      {/* Continuous Environment Panel (single persistent bot timeline — no threads) */}
      <div className="px px-card-hot mb-3.5 p-3">
        <div className="flex items-center justify-between border-b border-dashed border-[#12302e] pb-2">
          <span className="inline-flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-[#78ffe2]">
            <Sparkles className="h-3 w-3" />
            Shared Environment
          </span>
          <span className="px-led on" />
        </div>
        <div className="mt-2.5 space-y-1.5 text-[11px] text-[#b4d8d1]">
          <div className="flex items-center justify-between">
            <span className="text-[#8ab8b0]">Timeline</span>
            <span className="text-[#e8fffa]">Continuous ({messageCount})</span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1 text-[#8ab8b0]">
              <Cpu className="h-3 w-3 text-[#78ffe2]" />
              Brain
            </span>
            <span className="truncate text-right text-[#78ffe2]">{connectionLabel}</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[#8ab8b0]">Storage</span>
            <span className="text-[#e8fffa]">Local SQLite + Memory</span>
          </div>
        </div>
      </div>

      {/* Direct Desktop Environment Shortcuts */}
      <div className="mb-3.5">
        <div className="mb-1.5 px-1 text-[10px] font-bold uppercase tracking-[0.14em] text-[#8ab8b0]">
          Quick Directives
        </div>
        <div className="grid grid-cols-2 gap-1.5">
          {ENVIRONMENT_DIRECTIVES.map((item) => {
            const Icon = item.icon;
            return (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => (onRunPrompt ? onRunPrompt(item.prompt) : onUsePrompt(item.prompt))}
                  className="px px-sm px-btn flex items-center gap-1.5 px-2.5 py-2 text-left text-[10.5px] text-[#b4d8d1] hover:text-[#78ffe2]"
                >
                <Icon className="h-3 w-3 shrink-0 text-[#78ffe2]" />
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Persistent Memory Bank — takes full remaining height cleanly */}
      <div className="flex min-h-0 flex-1 flex-col border-t border-dashed border-[#1d4a48] pt-3">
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

        <div className="min-h-0 flex-1 space-y-0 overflow-y-auto pr-1">
          {notes.length === 0 ? (
            <p className="px-1 py-1 text-[11px] text-[#8ab8b0]">No notes stored yet.</p>
          ) : (
            notes.slice(0, 16).map((note) => (
              <div
                key={note.id}
                className="group flex items-start justify-between gap-2 border-b border-dashed border-[#12302e] py-1.5 text-[11.5px] text-[#b4d8d1] last:border-b-0"
              >
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 bg-[#1e3f3d] transition-colors duration-200 group-hover:bg-[#78ffe2]" />
                <button
                  type="button"
                  onClick={() => onUsePrompt(`Using my saved note "${note.text}", help me with this:`)}
                  className="min-w-0 flex-1 text-left leading-4 transition-colors duration-200 hover:text-[#78ffe2]"
                  title="Click to use in command"
                >
                  {note.text}
                </button>
                <button
                  type="button"
                  onClick={() => onDeleteNote(note.id)}
                  className="shrink-0 text-[#8ab8b0] opacity-0 transition-all duration-200 hover:text-[#ffb4a8] group-hover:opacity-100"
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
