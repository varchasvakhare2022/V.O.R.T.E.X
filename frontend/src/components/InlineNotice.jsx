import { RotateCcw } from "lucide-react";

export default function InlineNotice({ message, onRetry, onDismiss }) {
  if (!message) return null;

  return (
    <div className="mx-auto mb-6 flex max-w-4xl items-center justify-between gap-4 rounded-full border border-amber-300/10 bg-amber-300/[0.05] px-5 py-3 text-sm text-amber-100/80 backdrop-blur-xl">
      <p>{message}</p>
      <div className="flex items-center gap-2">
        {onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-slate-100 transition hover:border-cyan-300/20 hover:text-cyan-100"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Retry
          </button>
        ) : null}
        <button
          type="button"
          onClick={onDismiss}
          className="rounded-full px-3 py-1.5 text-amber-100/70 transition hover:bg-white/[0.05] hover:text-slate-100"
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}
