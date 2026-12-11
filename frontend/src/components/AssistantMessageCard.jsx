import { useState } from "react";
import { motion } from "framer-motion";
import { Check, Copy, Crosshair, ExternalLink, GraduationCap, RotateCcw, ShieldAlert, Sparkles, Volume2, Wrench, X } from "lucide-react";
import VisualDiagramCard from "@/components/VisualDiagramCard";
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
          className="inline-flex items-center gap-1 text-[#78ffe2] underline decoration-[#78ffe2]/60 underline-offset-2 hover:text-[#a8ffed]"
        >
          <span>{part}</span>
          <ExternalLink className="h-3 w-3" />
        </a>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

export default function AssistantMessageCard({
  message,
  onRetry,
  onSpeak,
  onConfirmAction,
  onCancelAction,
  onSelectTeachOption,
  onStartScreenTeach,
  isLatest = false,
}) {
  const isUser = message.role === "user";
  const [copied, setCopied] = useState(false);

  const toolsUsed = Array.isArray(message.toolResults) ? message.toolResults : [];
  const metadataTools = Array.isArray(message.metadata?.tools_used) ? message.metadata.tools_used : [];
  const confirmationPending =
    message.confirmationPending || message.metadata?.confirmation_pending || null;
  const teachPending =
    message.teachPending || message.metadata?.teach_pending || null;
  const diagram =
    message.metadata?.diagram ||
    toolsUsed.find((t) => Array.isArray(t?.data) && t.data[0]?.diagram)?.data?.[0]?.diagram ||
    null;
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
    <motion.article
      initial={{ opacity: 0, y: 8, scale: 0.985 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
      className={`group flex w-full ${isUser ? "justify-end" : "justify-start"}`}
    >
      <div className={`flex max-w-[85%] flex-col ${isUser ? "items-end" : "items-start"}`}>
        <div
          style={
            isUser
              ? { "--bc": "#2f7c74", "--fill": "#0a2a28" }
              : {
                  "--bc": isLatest ? "#4fbfa9" : "#1d4a48",
                  "--fill": "rgba(5, 18, 20, 0.97)",
                }
          }
          className="px relative w-full text-[#e8fffa] shadow-[0_10px_28px_rgba(0,0,0,0.4)]"
        >
          {/* Subtle white top hairline glint matching Roamies glass.js */}
          {!isUser ? (
            <span className="pointer-events-none absolute left-4 top-[1.5px] h-[1px] w-24 bg-white/45" />
          ) : null}

          {!isUser ? (
            <div className="flex items-center justify-between gap-4 border-b border-dashed border-[#12302e] px-4 py-2 text-[10.5px] uppercase tracking-[0.08em] text-[#8ab8b0]">
              <div className="flex items-center gap-2">
                <span className={`px-led ${message.streaming ? "busy" : isLatest ? "on" : ""}`} />
                <span className="font-semibold text-[#b4d8d1]">
                  {message.source === "proactive" ? "VORTEX PROACTIVE" : "VORTEX // RESPONSE"}
                </span>
                <span>· {formatRelativeTime(message.createdAt)}</span>
              </div>

              <div className="flex items-center gap-1.5 opacity-80 transition group-hover:opacity-100">
                <button
                  type="button"
                  onClick={handleCopy}
                  className="px px-btn inline-flex items-center gap-1 px-2 py-0.5 text-[10px] text-[#b4d8d1]"
                >
                  {copied ? <Check className="h-2.5 w-2.5 text-[#78ffe2]" /> : <Copy className="h-2.5 w-2.5" />}
                  {copied ? "Copied" : "Copy"}
                </button>
                {onSpeak ? (
                  <button
                    type="button"
                    onClick={() => onSpeak(message.content)}
                    className="px px-btn inline-flex items-center gap-1 px-2 py-0.5 text-[10px] text-[#b4d8d1]"
                  >
                    <Volume2 className="h-2.5 w-2.5 text-[#78ffe2]" />
                    Speak
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}

          <div className="px-4 py-3">
            <div className="whitespace-pre-wrap text-[13px] leading-[1.65] text-[#e8fffa]">
              {renderFormattedText(message.content)}
              {!isUser && message.streaming ? (
                <span className="ml-1 inline-block h-[14px] w-[7px] animate-pulse bg-[#78ffe2] align-middle" />
              ) : null}
            </div>

            {!isUser && diagram ? <VisualDiagramCard diagram={diagram} /> : null}

            {!isUser && confirmationPending && isLatest && (onConfirmAction || onCancelAction) ? (
              <div
                style={{ "--bc": "#ffd480", "--fill": "rgba(34, 24, 10, 0.92)" }}
                className="px mt-3 flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5"
              >
                <div className="flex flex-1 items-center gap-2 text-xs text-[#ffe8b3]">
                  <ShieldAlert className="h-4 w-4 shrink-0 text-[#ffd480]" />
                  <span>
                    Confirm <strong className="text-[#e8fffa]">{confirmationPending.tool_name || "action"}</strong>?
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onConfirmAction?.(confirmationPending)}
                    className="px px-btn px-btn-primary inline-flex items-center gap-1 px-3 py-1 text-[11px]"
                  >
                    <Check className="h-3 w-3" />
                    Approve
                  </button>
                  <button
                    type="button"
                    onClick={() => onCancelAction?.(confirmationPending)}
                    className="px px-btn px-btn-danger inline-flex items-center gap-1 px-3 py-1 text-[11px]"
                  >
                    <X className="h-3 w-3" />
                    Cancel
                  </button>
                </div>
              </div>
            ) : null}

            {!isUser && teachPending && isLatest && (onSelectTeachOption || onStartScreenTeach || onCancelAction) ? (
              <div
                style={{ "--bc": "#78ffe2", "--fill": "rgba(6, 26, 28, 0.95)" }}
                className="px mt-3 space-y-2.5 px-3.5 py-3"
              >
                <div className="flex items-center justify-between gap-2 text-xs text-[#78ffe2]">
                  <div className="flex items-center gap-2 font-bold uppercase tracking-[0.06em]">
                    <GraduationCap className="h-4 w-4 shrink-0" />
                    <span>Teach VORTEX · {teachPending.app || "Active Screen"}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => onCancelAction?.()}
                    className="text-[10.5px] text-[#8ab8b0] hover:text-[#ffb4a8]"
                  >
                    Skip
                  </button>
                </div>
                {Array.isArray(teachPending.candidates) && teachPending.candidates.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {teachPending.candidates.slice(0, 4).map((cand, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => onSelectTeachOption?.(String(idx + 1), cand)}
                        className="px px-sm px-btn px-2.5 py-1 text-[10.5px] text-[#e8fffa]"
                      >
                        #{idx + 1} {cand.label || cand.name || "Element"}
                      </button>
                    ))}
                  </div>
                ) : null}
                {onStartScreenTeach ? (
                  <div className="flex flex-wrap items-center gap-2 pt-0.5">
                    <button
                      type="button"
                      onClick={() => onStartScreenTeach(teachPending)}
                      className="px px-sm px-btn px-btn-primary inline-flex items-center gap-1.5 px-3 py-1 text-[11px]"
                    >
                      <Crosshair className="h-3.5 w-3.5" />
                      Teach by Clicking on Screen
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}

            {!isUser && (toolsUsed.length > 0 || metadataTools.length > 0 || memoriesCount > 0) ? (
              <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-dashed border-[#12302e] pt-2.5">
                {toolsUsed.map((tool, index) => (
                  <span
                    key={`${tool.name}-${index}`}
                    style={
                      tool.success
                        ? { "--bc": "#2f7c74", "--fill": "#0a2426" }
                        : { "--bc": "#ffb4a8", "--fill": "#281110" }
                    }
                    className={`px inline-flex items-center gap-1 px-2.5 py-0.5 text-[10.5px] uppercase tracking-[0.05em] ${
                      tool.success ? "text-[#78ffe2]" : "text-[#ffb4a8]"
                    }`}
                  >
                    <Wrench className="h-2.5 w-2.5" />
                    {tool.name}
                  </span>
                ))}
                {toolsUsed.length === 0 &&
                  metadataTools.map((name) => (
                    <span
                      key={name}
                      style={{ "--bc": "#2f7c74", "--fill": "#0a2426" }}
                      className="px inline-flex items-center gap-1 px-2.5 py-0.5 text-[10.5px] uppercase tracking-[0.05em] text-[#78ffe2]"
                    >
                      <Wrench className="h-2.5 w-2.5" />
                      {name}
                    </span>
                  ))}
                {memoriesCount > 0 ? (
                  <span
                    style={{ "--bc": "#2f7c74", "--fill": "#0a2426" }}
                    className="px inline-flex items-center gap-1 px-2.5 py-0.5 text-[10.5px] uppercase tracking-[0.05em] text-[#b4d8d1]"
                  >
                    <Sparkles className="h-2.5 w-2.5 text-[#78ffe2]" />
                    {memoriesCount} memory match
                  </span>
                ) : null}
              </div>
            ) : null}

            {!isUser && uniqueSources.length > 0 ? (
              <div className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-dashed border-[#12302e] pt-2 text-[11px] text-[#8ab8b0]">
                <span className="uppercase tracking-[0.06em] text-[#8ab8b0]">Sources:</span>
                {uniqueSources.slice(0, 4).map((src) => (
                  <a
                    key={src.url}
                    href={src.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[#78ffe2] underline decoration-[#78ffe2]/50 underline-offset-2 hover:text-[#a8ffed]"
                  >
                    <span className="max-w-[180px] truncate">{src.title || src.url}</span>
                    <ExternalLink className="h-3 w-3 shrink-0" />
                  </a>
                ))}
              </div>
            ) : null}
          </div>
        </div>

        {isUser ? (
          <div className="mt-1 flex items-center gap-2 px-1 text-[10.5px] uppercase tracking-[0.1em] text-[#8ab8b0]">
            <span>You · {formatRelativeTime(message.createdAt)}</span>
            {message.status === "failed" && onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="px px-btn px-btn-danger inline-flex items-center gap-1 px-2 py-0.5 text-[10px]"
              >
                <RotateCcw className="h-2.5 w-2.5" />
                Retry
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
    </motion.article>
  );
}
