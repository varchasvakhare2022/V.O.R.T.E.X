import { useState } from "react";
import { Check, Copy, Cpu, ExternalLink, RotateCcw, Sparkles, Volume2, Wrench } from "lucide-react";
import { formatRelativeTime } from "@/lib/utils";

function renderFormattedText(content) {
  const parts = String(content || "").split(/(https?:\/\/[^\s)]+)/g);
  return parts.map((part, idx) => {
    if (/^https?:\/\/[^\s)]+$/i.test(part)) {
      return (
        <a
          key={`${idx}-${part}`}
          href={part}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 text-cyan-300 underline decoration-cyan-400/40 underline-offset-2 hover:text-cyan-200"
        >
          <span>{part}</span>
          <ExternalLink className="h-3 w-3" />
        </a>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

export default function AssistantMessageCard({ message, onRetry, onSpeak }) {
  const isUser = message.role === "user";
  const [copied, setCopied] = useState(false);

  const toolsUsed = Array.isArray(message.toolResults) ? message.toolResults : [];
  const metadataTools = Array.isArray(message.metadata?.tools_used) ? message.metadata.tools_used : [];
  const memoriesCount =
    (Array.isArray(message.retrievedMemories) && message.retrievedMemories.length) ||
    (Array.isArray(message.metadata?.retrieved_message_ids) && message.metadata.retrieved_message_ids.length) ||
    0;

  const uniqueSources = [];
  const seenUrls = new Set();
  for (const tool of toolsUsed) {
    for (const src of tool?.sources || []) {
      if (src?.url && !seenUrls.has(src.url) && /^https?:\/\//i.test(src.url)) {
        seenUrls.add(src.url);
        uniqueSources.push(src);
      }
    }
  }

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    } catch {
      setCopied(false);
    }
  };

  return (
    <article className={`group flex w-full ${isUser ? "justify-end" : "justify-start"}`}>
      <div className={`max-w-[82%] ${isUser ? "items-end" : "items-start"} flex flex-col`}>
        <div
          className={`rounded-2xl px-5 py-3.5 shadow-[0_14px_40px_rgba(2,6,23,0.35)] ${
            isUser
              ? "border border-cyan-300/25 bg-[linear-gradient(135deg,rgba(14,116,144,0.48),rgba(37,99,235,0.36))] text-slate-50"
              : "border border-white/10 bg-[linear-gradient(180deg,rgba(12,18,38,0.92),rgba(8,13,28,0.92))] text-slate-100"
          }`}
        >
          <div className="whitespace-pre-wrap text-[14.5px] leading-7">
            {renderFormattedText(message.content)}
          </div>

          {!isUser && (toolsUsed.length > 0 || metadataTools.length > 0 || memoriesCount > 0) ? (
            <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-white/8 pt-2.5">
              {toolsUsed.map((tool, index) => (
                <span
                  key={`${tool.name}-${index}`}
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] ${
                    tool.success
                      ? "border-cyan-400/30 bg-cyan-400/10 text-cyan-200"
                      : "border-amber-400/30 bg-amber-400/10 text-amber-200"
                  }`}
                >
                  <Wrench className="h-3 w-3" />
                  {tool.name}
                </span>
              ))}
              {toolsUsed.length === 0 &&
                metadataTools.map((name) => (
                  <span
                    key={name}
                    className="inline-flex items-center gap-1 rounded-full border border-cyan-400/30 bg-cyan-400/10 px-2.5 py-0.5 text-[11px] text-cyan-200"
                  >
                    <Wrench className="h-3 w-3" />
                    {name}
                  </span>
                ))}
              {memoriesCount > 0 ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-violet-400/30 bg-violet-400/10 px-2.5 py-0.5 text-[11px] text-violet-200">
                  <Sparkles className="h-3 w-3" />
                  {memoriesCount} memory match
                </span>
              ) : null}
            </div>
          ) : null}

          {!isUser && uniqueSources.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {uniqueSources.slice(0, 4).map((src) => (
                <a
                  key={src.url}
                  href={src.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-slate-300 transition hover:border-cyan-400/35 hover:text-cyan-200"
                >
                  <span className="max-w-[180px] truncate">{src.title || src.url}</span>
                  <ExternalLink className="h-3 w-3 shrink-0" />
                </a>
              ))}
            </div>
          ) : null}
        </div>

        <div className="mt-1.5 flex items-center gap-3 px-1 text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1 uppercase tracking-[0.12em]">
            {!isUser ? <Cpu className="h-3 w-3 text-cyan-300" /> : null}
            {isUser ? "You" : "VORTEX"} · {formatRelativeTime(message.createdAt)}
          </span>

          <div className="flex items-center gap-1.5 opacity-0 transition group-hover:opacity-100">
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[11px] text-slate-300 hover:border-cyan-400/30 hover:text-cyan-200"
            >
              {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
              {copied ? "Copied" : "Copy"}
            </button>
            {!isUser && onSpeak ? (
              <button
                type="button"
                onClick={() => onSpeak(message.content)}
                className="inline-flex items-center gap-1 rounded-md border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[11px] text-slate-300 hover:border-cyan-400/30 hover:text-cyan-200"
              >
                <Volume2 className="h-3 w-3" />
                Speak
              </button>
            ) : null}
            {message.status === "failed" && onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1 rounded-md border border-rose-400/30 bg-rose-500/15 px-2 py-0.5 text-[11px] text-rose-200"
              >
                <RotateCcw className="h-3 w-3" />
                Retry
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </article>
  );
}
