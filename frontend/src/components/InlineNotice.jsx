import { RotateCcw } from "lucide-react";

export default function InlineNotice({ message, onRetry, onDismiss }) {
  if (!message) return null;

  return (
    <div
      style={{ "--bc": "#ffb4a8", "--fill": "rgba(32, 14, 13, 0.94)" }}
      className="px dissolve-in mx-auto mb-4 flex max-w-4xl items-center justify-between gap-4 px-4 py-2.5 text-xs text-[#ffb4a8]"
    >
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="px-led danger shrink-0" />
        <p className="truncate">{message}</p>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="px px-btn inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px]"
          >
            <RotateCcw className="h-3 w-3" />
            Retry
          </button>
        ) : null}
        <button
          type="button"
          onClick={onDismiss}
          className="px px-btn px-2.5 py-1 text-[11px] text-[#b4d8d1]"
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}
