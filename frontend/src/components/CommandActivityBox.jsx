import { AnimatePresence, motion } from "framer-motion";
import { Check, ExternalLink, Globe, Terminal, X } from "lucide-react";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";

const EASE_OUT = [0.22, 1, 0.36, 1];

/**
 * Roamies-inspired animated box that materializes smoothly via Framer Motion springs
 * + corner-grow transform when VORTEX thinks, searches the web, or drives desktop actions.
 */
export default function CommandActivityBox({
  activity,
  compact = false,
  onDismiss = null,
}) {
  if (!activity) return null;

  const isError = activity.phase === "error";
  const isComplete = activity.phase === "complete";
  const isBusy = !isComplete && !isError;
  const steps = Array.isArray(activity.steps) ? activity.steps : [];
  const doneCount = steps.filter((s) => s.state === "ok" || s.state === "bad").length;
  const sources = Array.isArray(activity.sources) ? activity.sources : [];

  const borderColor = isError ? "#ffb4a8" : isBusy ? "#78ffe2" : "#4fbfa9";
  const form = isBusy ? activity.form || "sphere" : "sphere";
  const HeaderIcon = activity.kind === "web" ? Globe : Terminal;

  return (
    <motion.section
      layout="position"
      initial={{ opacity: 0, scale: 0.92, y: -6 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.94, y: -4 }}
      transition={{ duration: 0.24, ease: EASE_OUT }}
      style={{ "--bc": borderColor, "--fill": "rgba(5, 18, 20, 0.97)" }}
      className={`px relative overflow-hidden p-[2px] text-[#e8fffa] shadow-[0_14px_38px_rgba(0,0,0,0.55)] ${
        compact ? "w-[332px] max-w-[90vw]" : "w-full max-w-2xl"
      }`}
    >
      {/* White top glint hairline + sweeping phosphor beam while searching/working */}
      <span className="pointer-events-none absolute left-5 top-[1px] z-20 h-[1.5px] w-24 bg-white/55" />
      {isBusy ? (
        <div className="pointer-events-none absolute inset-x-3 bottom-[1px] z-20 h-[2px] overflow-hidden">
          <span className="vortex-edge-scan block h-full w-14 bg-[#78ffe2] shadow-[0_0_8px_#78ffe2]" />
        </div>
      ) : null}

      <div className="bg-[rgba(5,18,20,0.97)]">
        {/* Card header strip matching Roamies Trail / Research card */}
        <div className="flex items-center justify-between gap-2 border-b border-dashed border-[#12302e] bg-[#78ffe2]/[0.05] px-3.5 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex items-center gap-1" aria-hidden="true">
              <span className={`px-led ${isError ? "danger" : isBusy ? "busy" : "on"}`} />
              <span className="inline-block h-[5px] w-[5px] bg-[#0e5c60]" />
            </span>
            <HeaderIcon className={`h-3.5 w-3.5 shrink-0 ${isError ? "text-[#ffb4a8]" : "text-[#78ffe2]"}`} />
            <span className="truncate text-[10.5px] font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
              {activity.label || "Processing command"}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {steps.length > 0 ? (
              <span className="text-[10px] uppercase tracking-[0.08em] text-[#8ab8b0] tabular-nums">
                {doneCount} of {steps.length}
              </span>
            ) : null}
            {onDismiss ? (
              <button
                type="button"
                onClick={onDismiss}
                className="inline-flex h-5 w-5 items-center justify-center text-[#8ab8b0] transition hover:bg-[#0d2a2a] hover:text-[#e8fffa]"
                title="Dismiss"
              >
                <X className="h-3 w-3" />
              </button>
            ) : null}
          </div>
        </div>

        {/* Body: transforming JARVIS core + chasing thought dots + live step trail */}
        <div className="space-y-2.5 px-3.5 py-3">
          <div className="flex items-center gap-3">
            <VortexCoreCanvas
              state={isError ? "warning" : isBusy ? "thinking" : "standby"}
              form={form}
              glyph={activity.glyph || null}
              size={compact ? 42 : 48}
              interactive={false}
            />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                {isBusy ? (
                  <span className="inline-flex items-center gap-1.5" aria-hidden="true">
                    {[0, 1, 2].map((i) => (
                      <span
                        key={i}
                        style={{ animationDelay: `${i * 0.16}s` }}
                        className="vortex-thought-dot inline-block h-[5px] w-[5px] bg-[#78ffe2]"
                      />
                    ))}
                  </span>
                ) : null}
                <span className="truncate text-xs font-medium text-[#78ffe2]">
                  {isBusy
                    ? form === "search"
                      ? "Scanning live sources & creating context..."
                      : form === "reticle"
                        ? "Locking target coordinates & driving action..."
                        : form === "bars"
                          ? "Modulating system telemetry & hardware..."
                          : "Evaluating request..."
                    : isError
                      ? "Interrupted"
                      : "Sequence complete"}
                </span>
              </div>
              {activity.detail ? (
                <p className="mt-0.5 truncate text-[11px] text-[#8ab8b0]" title={activity.detail}>
                  {activity.detail}
                </p>
              ) : null}
            </div>
          </div>

          {/* Step trail rows (pulsing ring while now -> spring check tick + strikeout on ok) */}
          <AnimatePresence initial={false}>
            {steps.length > 0 ? (
              <motion.div
                layout
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="space-y-1.5 border-t border-dashed border-[#12302e] pt-2"
              >
                {steps.map((step, i) => {
                  const state = step.state || "pending";
                  const isNow = state === "now";
                  const isOk = state === "ok";
                  const isBad = state === "bad";
                  return (
                    <motion.div
                      key={`${step.index ?? i}-${step.label}`}
                      layout="position"
                      initial={{ opacity: 0, x: -6 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={{ duration: 0.2, delay: i * 0.03, ease: EASE_OUT }}
                      className={`flex items-start gap-2.5 px-2 py-1.5 text-[11px] transition-colors duration-200 ${
                        isNow ? "bg-[#78ffe2]/[0.07]" : ""
                      }`}
                    >
                      <div className="relative mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center">
                        {isNow ? (
                          <>
                            <span className="vortex-pulse-ring absolute inset-0 rounded-full border border-[#78ffe2]" />
                            <span className="h-2.5 w-2.5 rounded-full border-2 border-[#78ffe2] bg-[#78ffe2]/30" />
                          </>
                        ) : isOk ? (
                          <motion.span
                            initial={{ scale: 0.4, opacity: 0 }}
                            animate={{ scale: 1, opacity: 1 }}
                            transition={{ type: "spring", stiffness: 420, damping: 20 }}
                            className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-[#28c4b8] bg-[#0a2a28] text-[#78ffe2]"
                          >
                            <Check className="h-2.5 w-2.5" />
                          </motion.span>
                        ) : isBad ? (
                          <motion.span
                            initial={{ scale: 0.5, opacity: 0 }}
                            animate={{ scale: 1, opacity: 1 }}
                            className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-[#ffb4a8] bg-[#281110] text-[#ffb4a8]"
                          >
                            <X className="h-2.5 w-2.5" />
                          </motion.span>
                        ) : (
                          <span className="h-2.5 w-2.5 rounded-full border border-[#2f7c74]" />
                        )}
                      </div>

                      <div className="min-w-0 flex-1">
                        <div
                          className={`truncate font-medium transition-colors duration-200 ${
                            isNow
                              ? "text-[#e8fffa]"
                              : isBad
                                ? "text-[#ffb4a8]"
                                : isOk
                                  ? "text-[#8ab8b0] line-through decoration-[#28c4b8]/70 decoration-2"
                                  : "text-[#8ab8b0]"
                          }`}
                        >
                          {step.label}
                        </div>
                        {step.summary && isOk ? (
                          <motion.div
                            initial={{ opacity: 0 }}
                            animate={{ opacity: 1 }}
                            className="mt-0.5 truncate text-[10px] text-[#8ab8b0]"
                          >
                            {step.summary}
                          </motion.div>
                        ) : step.detail && isNow ? (
                          <div className="mt-0.5 truncate text-[10px] text-[#78ffe2]/80">{step.detail}</div>
                        ) : null}
                      </div>
                    </motion.div>
                  );
                })}
              </motion.div>
            ) : null}
          </AnimatePresence>

          {/* Extracted live source pills when web search hits return */}
          <AnimatePresence initial={false}>
            {sources.length > 0 ? (
              <motion.div
                layout
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.2, ease: EASE_OUT }}
                className="flex flex-wrap gap-1.5 border-t border-dashed border-[#12302e] pt-2"
              >
                {sources.map((src, idx) => (
                  <motion.a
                    key={src.url}
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ duration: 0.18, delay: idx * 0.04, ease: EASE_OUT }}
                    href={src.url}
                    target="_blank"
                    rel="noreferrer"
                    style={{ "--bc": "#2f7c74", "--fill": "#071a1c" }}
                    className="px inline-flex max-w-full items-center gap-1 px-2 py-0.5 text-[10px] text-[#78ffe2] hover:text-[#a8ffed]"
                    title={src.url}
                  >
                    <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                    <span className="truncate">{src.title || src.url}</span>
                  </motion.a>
                ))}
              </motion.div>
            ) : null}
          </AnimatePresence>
        </div>
      </div>
    </motion.section>
  );
}
