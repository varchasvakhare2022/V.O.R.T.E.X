import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUp, Crop, Crosshair, Eye, Maximize2, MessageSquarePlus, Mic, MicOff, PanelTop, VolumeX, X } from "lucide-react";
import CommandActivityBox from "@/components/CommandActivityBox";
import LiveWaveformBars from "@/components/LiveWaveformBars";
import VisualDiagramCard from "@/components/VisualDiagramCard";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";
import { askScreenRegion } from "@/services/chatService";

const ORB_RADIUS = 38;
const MARGIN = 24;
const EASE_OUT = [0.22, 1, 0.36, 1];

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function loadSavedOrbPos() {
  if (typeof window === "undefined") return { x: 1120, y: 620 };
  const defX = Math.max(MARGIN + ORB_RADIUS, window.innerWidth - 122);
  const defY = Math.max(MARGIN + ORB_RADIUS, window.innerHeight - 132);
  try {
    const raw = window.localStorage.getItem("vortex-orb-pos");
    if (!raw) return { x: defX, y: defY };
    const parsed = JSON.parse(raw);
    if (typeof parsed?.x === "number" && typeof parsed?.y === "number") {
      return {
        x: clamp(parsed.x, MARGIN + ORB_RADIUS, Math.max(MARGIN + ORB_RADIUS, window.innerWidth - ORB_RADIUS - MARGIN)),
        y: clamp(parsed.y, MARGIN + ORB_RADIUS, Math.max(MARGIN + ORB_RADIUS, window.innerHeight - ORB_RADIUS - MARGIN)),
      };
    }
  } catch {
    // Ignore corrupt coordinates
  }
  return { x: defX, y: defY };
}

export default function FloatingOrbOverlay() {
  const [orbState, setOrbState] = useState({
    locked: false,
    coreState: "standby",
    coreForm: "sphere",
    coreGlyph: null,
    audioLevel: 0,
    isSpeaking: false,
    alwaysOnMic: true,
    sentinelLabel: "Always listening",
    companionLook: "jarvis",
    screenAnnotations: [],
    toast: null,
    activity: null,
    streamingText: null,
    latestReplyText: null,
    latestReplyId: null,
    latestDiagram: null,
    teachPending: null,
    confirmationPending: null,
    snipDismissAt: 0,
  });

  const toPhysicalRect = useCallback((rect) => {
    if (!rect) return null;
    const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
    const ox = typeof window !== "undefined" ? Number(window.screenX || 0) : 0;
    const oy = typeof window !== "undefined" ? Number(window.screenY || 0) : 0;
    return {
      x: Math.max(0, Math.round((rect.x + ox) * dpr)),
      y: Math.max(0, Math.round((rect.y + oy) * dpr)),
      w: Math.max(16, Math.round(rect.w * dpr)),
      h: Math.max(16, Math.round(rect.h * dpr)),
    };
  }, []);

  const initialPos = useMemo(() => loadSavedOrbPos(), []);
  const [pos, setPos] = useState(initialPos);
  const [dragging, setDragging] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [askOpen, setAskOpen] = useState(false);
  const [askText, setAskText] = useState("");
  const [replyOpen, setReplyOpen] = useState(false);
  const [replyHovered, setReplyHovered] = useState(false);
  const [dockHint, setDockHint] = useState("");
  const [capsuleMode, setCapsuleMode] = useState(false);
  const [snipMode, setSnipMode] = useState(false);
  const [snipRect, setSnipRect] = useState(null);
  const [snipPoints, setSnipPoints] = useState([]);
  const [snipAskOpen, setSnipAskOpen] = useState(false);
  const [snipQuestion, setSnipQuestion] = useState("");
  const [snipBusy, setSnipBusy] = useState(false);
  const [snipOutcome, setSnipOutcome] = useState(null);
  const [annotationsHidden, setAnnotationsHidden] = useState(false);
  const [teachPick, setTeachPick] = useState(null);

  const anchorRef = useRef(null);
  const orbShellRef = useRef(null);
  const replyScrollRef = useRef(null);
  const askInputRef = useRef(null);
  const snipInputRef = useRef(null);
  const snipDragRef = useRef(null);
  const snipRectRef = useRef(null);
  const lastSnipDismissRef = useRef(0);
  const teachPickRef = useRef(null);
  teachPickRef.current = teachPick;
  const dragRef = useRef(null);
  const lastReplyIdRef = useRef(null);
  const lastInteractiveRef = useRef(null);
  const lastPointerRef = useRef({ x: -1, y: -1 });
  const targetPosRef = useRef({ ...initialPos });
  const renderPosRef = useRef({ ...initialPos });
  const tiltRef = useRef(0);
  const hoverScaleRef = useRef(1);
  const hoveredRef = useRef(false);
  hoveredRef.current = hovered;
  const hoverLeaveTimerRef = useRef(null);
  const askOpenRef = useRef(false);
  askOpenRef.current = askOpen;

  const setPassThrough = useCallback((interactive) => {
    const ignore = !interactive;
    if (lastInteractiveRef.current === ignore) return;
    lastInteractiveRef.current = ignore;
    window.vortexDesktop?.setOrbIgnoreMouse?.(ignore);
  }, []);

  const refreshHitAtLastPointer = useCallback(() => {
    if (dragRef.current?.moved || askOpenRef.current || teachPickRef.current) {
      setPassThrough(true);
      return;
    }
    const { x, y } = lastPointerRef.current;
    if (x < 0 || y < 0) return;
    const hitEl = document.elementFromPoint(x, y)?.closest?.('[data-vortex-hit="true"]');
    setPassThrough(Boolean(hitEl));
  }, [setPassThrough]);

  const enterHover = useCallback(() => {
    if (hoverLeaveTimerRef.current) {
      clearTimeout(hoverLeaveTimerRef.current);
      hoverLeaveTimerRef.current = null;
    }
    setHovered(true);
    setPassThrough(true);
  }, [setPassThrough]);

  const leaveHover = useCallback(() => {
    if (hoverLeaveTimerRef.current) {
      clearTimeout(hoverLeaveTimerRef.current);
    }
    hoverLeaveTimerRef.current = setTimeout(() => {
      hoverLeaveTimerRef.current = null;
      setHovered(false);
      setDockHint("");
    }, 110);
  }, []);

  // 60fps damped spring position + velocity micro-tilt (zero React re-renders during drag!)
  useEffect(() => {
    let rafId = 0;
    let last = performance.now();

    const step = (now) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000));
      last = now;
      const damp = 1 - Math.exp(-22 * dt);

      const tx = targetPosRef.current.x;
      const ty = targetPosRef.current.y;
      const prevX = renderPosRef.current.x;
      const prevY = renderPosRef.current.y;

      renderPosRef.current.x += (tx - prevX) * damp;
      renderPosRef.current.y += (ty - prevY) * damp;

      const vx = (renderPosRef.current.x - prevX) / dt;
      const targetTilt = clamp(vx * 0.015, -11, 11);
      tiltRef.current += (targetTilt - tiltRef.current) * (1 - Math.exp(-16 * dt));

      const targetHoverScale = dragRef.current?.moved ? 1.09 : hoveredRef.current ? 1.075 : 1;
      hoverScaleRef.current += (targetHoverScale - hoverScaleRef.current) * (1 - Math.exp(-15 * dt));

      if (anchorRef.current) {
        const rx = Math.round(renderPosRef.current.x - ORB_RADIUS);
        const ry = Math.round(renderPosRef.current.y - ORB_RADIUS);
        anchorRef.current.style.transform = `translate3d(${rx}px, ${ry}px, 0)`;
      }
      if (orbShellRef.current) {
        orbShellRef.current.style.transform = `rotate(${tiltRef.current.toFixed(2)}deg) scale(${hoverScaleRef.current.toFixed(4)})`;
      }

      rafId = requestAnimationFrame(step);
    };

    rafId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(rafId);
  }, []);

  useEffect(() => {
    const prevHtmlBg = document.documentElement.style.background;
    const prevBodyBg = document.body.style.background;
    document.documentElement.style.background = "transparent";
    document.body.style.background = "transparent";
    setPassThrough(false);

    const onResize = () => {
      const clamped = {
        x: clamp(targetPosRef.current.x, MARGIN + ORB_RADIUS, Math.max(MARGIN + ORB_RADIUS, window.innerWidth - ORB_RADIUS - MARGIN)),
        y: clamp(targetPosRef.current.y, MARGIN + ORB_RADIUS, Math.max(MARGIN + ORB_RADIUS, window.innerHeight - ORB_RADIUS - MARGIN)),
      };
      targetPosRef.current = clamped;
      setPos(clamped);
    };

    const onPointerMove = (e) => {
      lastPointerRef.current = { x: e.clientX, y: e.clientY };
      if (dragRef.current?.moved || askOpenRef.current || teachPickRef.current) {
        setPassThrough(true);
        return;
      }
      const hitEl = document.elementFromPoint(e.clientX, e.clientY)?.closest?.('[data-vortex-hit="true"]');
      setPassThrough(Boolean(hitEl));
    };

    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        setAskOpen(false);
        setReplyOpen(false);
        setSnipMode(false);
        setSnipAskOpen(false);
        setSnipRect(null);
        snipRectRef.current = null;
        setSnipPoints([]);
        window.vortexDesktop?.sendOrbCommand?.({ type: "snip_region_cleared" });
        if (teachPickRef.current) {
          setTeachPick(null);
          setPassThrough(false);
          window.vortexDesktop?.completeTeachPick?.({ cancelled: true });
        }
      }
    };

    const unsubState = window.vortexDesktop?.onOrbState?.((payload) => {
      if (payload && typeof payload === "object") {
        setOrbState((prev) => {
          if (payload.screenAnnotations && payload.screenAnnotations.length > 0 && payload.latestReplyId !== prev.latestReplyId) {
            setAnnotationsHidden(false);
          }
          return { ...prev, ...payload };
        });
      }
    });

    const unsubAsk = window.vortexDesktop?.onOrbAsk?.(() => {
      setCapsuleMode(false);
      setAskOpen(true);
      setPassThrough(true);
      setTimeout(() => askInputRef.current?.focus(), 40);
    });

    const unsubSnip = window.vortexDesktop?.onOrbSnip?.(() => {
      setSnipMode(true);
      setSnipAskOpen(false);
      setSnipRect(null);
      snipRectRef.current = null;
      setSnipPoints([]);
      setPassThrough(true);
    });

    const unsubTeachPick = window.vortexDesktop?.onTeachPick?.((payload) => {
      setTeachPick(payload || { goal: "", candidates: [] });
      setPassThrough(true);
    });

    window.addEventListener("resize", onResize);
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("keydown", onKeyDown);

    return () => {
      unsubState?.();
      unsubAsk?.();
      unsubSnip?.();
      unsubTeachPick?.();
      window.removeEventListener("resize", onResize);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("keydown", onKeyDown);
      if (hoverLeaveTimerRef.current) clearTimeout(hoverLeaveTimerRef.current);
      document.documentElement.style.background = prevHtmlBg;
      document.body.style.background = prevBodyBg;
    };
  }, [setPassThrough]);

  // Close snip picker if DesktopChatPage already fulfilled it via voice
  useEffect(() => {
    if (orbState.snipDismissAt && orbState.snipDismissAt !== lastSnipDismissRef.current) {
      lastSnipDismissRef.current = orbState.snipDismissAt;
      setSnipMode(false);
      setSnipAskOpen(false);
      setSnipRect(null);
      snipRectRef.current = null;
      setSnipPoints([]);
      setSnipOutcome(null);
    }
  }, [orbState.snipDismissAt]);

  // Open floating research/reply card automatically while streaming or on new reply
  useEffect(() => {
    if (orbState.streamingText) {
      setSnipOutcome(null);
      setReplyOpen(true);
      return;
    }
    if (orbState.latestReplyId && orbState.latestReplyId !== lastReplyIdRef.current) {
      lastReplyIdRef.current = orbState.latestReplyId;
      setSnipOutcome(null);
      if (orbState.latestReplyText) {
        setReplyOpen(true);
      }
    }
  }, [orbState.streamingText, orbState.latestReplyId, orbState.latestReplyText]);

  // Keep streaming reply smoothly scrolled to newest line
  useEffect(() => {
    if (replyOpen && replyScrollRef.current && (orbState.streamingText || orbState.latestReplyText)) {
      replyScrollRef.current.scrollTop = replyScrollRef.current.scrollHeight;
    }
  }, [replyOpen, orbState.streamingText, orbState.latestReplyText]);

  // Auto-dismiss reply card after dwell when idle & not hovered & not waiting for teach/confirm
  useEffect(() => {
    if (
      !replyOpen ||
      orbState.streamingText ||
      orbState.isSpeaking ||
      replyHovered ||
      orbState.teachPending ||
      orbState.confirmationPending ||
      snipOutcome?.confirmationPending
    ) {
      return undefined;
    }
    const timer = setTimeout(() => setReplyOpen(false), 12000);
    return () => clearTimeout(timer);
  }, [replyOpen, orbState.streamingText, orbState.isSpeaking, replyHovered, orbState.teachPending, orbState.confirmationPending, snipOutcome?.confirmationPending]);

  // Smooth spring drag handling
  useEffect(() => {
    const onMove = (e) => {
      const d = dragRef.current;
      if (!d) return;
      const dx = e.clientX - d.startX;
      const dy = e.clientY - d.startY;
      if (!d.moved && Math.hypot(dx, dy) > 5) {
        d.moved = true;
        setDragging(true);
      }
      if (d.moved) {
        setPassThrough(true);
        const nx = clamp(
          d.origX + dx,
          MARGIN + ORB_RADIUS,
          Math.max(MARGIN + ORB_RADIUS, window.innerWidth - ORB_RADIUS - MARGIN),
        );
        const ny = clamp(
          d.origY + dy,
          MARGIN + ORB_RADIUS,
          Math.max(MARGIN + ORB_RADIUS, window.innerHeight - ORB_RADIUS - MARGIN),
        );
        const nextPos = { x: nx, y: ny };
        d.lastPos = nextPos;
        targetPosRef.current = nextPos;
      }
    };

    const onUp = () => {
      const d = dragRef.current;
      if (!d) return;
      dragRef.current = null;
      setDragging(false);
      if (d.moved) {
        setPos(d.lastPos);
        try {
          window.localStorage.setItem("vortex-orb-pos", JSON.stringify(d.lastPos));
        } catch {
          // Ignore storage failure
        }
      } else {
        setAskOpen((prev) => {
          const next = !prev;
          if (next) {
            setPassThrough(true);
            window.vortexDesktop?.focusOrbWindow?.();
            setTimeout(() => askInputRef.current?.focus(), 40);
          }
          return next;
        });
      }
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [setPassThrough]);

  const handleSubmitAsk = async (e) => {
    e?.preventDefault?.();
    const clean = askText.trim();
    if (!clean) return;
    setAskText("");
    setAskOpen(false);
    setPassThrough(false);
    await window.vortexDesktop?.sendOrbCommand?.({ type: "submit_prompt", text: clean });
  };

  const handleSubmitSnip = async (e) => {
    e?.preventDefault?.();
    const activeRect = snipRectRef.current || snipRect;
    if (!activeRect || snipBusy) return;
    setSnipBusy(true);
    setPassThrough(true);
    window.vortexDesktop?.sendOrbCommand?.({ type: "snip_region_cleared" });
    try {
      const phys = toPhysicalRect(activeRect);
      const res = await askScreenRegion({
        ...phys,
        question: snipQuestion.trim() || "Explain what is selected in this screen area.",
      });
      setSnipOutcome({
        text: res.answer || "Inspected selected area.",
        confirmationPending: res.confirmation_pending || null,
      });
      setSnipAskOpen(false);
      setSnipMode(false);
      setSnipRect(null);
      snipRectRef.current = null;
      setSnipPoints([]);
      setSnipQuestion("");
      setReplyOpen(true);
    } catch {
      setSnipAskOpen(false);
      setSnipMode(false);
    } finally {
      setSnipBusy(false);
      setPassThrough(false);
    }
  };

  const openLeft = useMemo(() => {
    if (typeof window === "undefined") return true;
    return pos.x > window.innerWidth * 0.45;
  }, [pos.x]);

  const openUp = useMemo(() => {
    if (typeof window === "undefined") return true;
    return pos.y > window.innerHeight * 0.45;
  }, [pos.y]);

  const nearRightEdge = typeof window !== "undefined" && pos.x > window.innerWidth - 170;
  const nearBottomEdge = typeof window !== "undefined" && pos.y > window.innerHeight - 156;

  const coreState = orbState.coreState || "standby";
  const coreForm = orbState.coreForm || "sphere";
  const coreGlyph = orbState.coreGlyph || null;
  const activity = orbState.activity || null;
  const isStreaming = Boolean(orbState.streamingText);
  const shownReplyText = snipOutcome?.text || orbState.streamingText || (replyOpen ? orbState.latestReplyText : "");
  const activeConfirmation = !isStreaming ? (snipOutcome?.confirmationPending || orbState.confirmationPending || null) : null;
  const showReplyCard = Boolean(shownReplyText && replyOpen);
  const shownDiagram = !isStreaming && !snipOutcome ? orbState.latestDiagram : null;
  const activeAnnotations = !annotationsHidden && Array.isArray(orbState.screenAnnotations) ? orbState.screenAnnotations : [];
  const showActivityBox = Boolean(activity && (!showReplyCard || (activity.phase !== "complete" && !isStreaming)));
  const showThoughtCapsule = Boolean(!showActivityBox && !showReplyCard && (coreState === "thinking" || coreState === "listening"));
  const hasAdjacentBox = Boolean(showActivityBox || showThoughtCapsule || showReplyCard);
  const showDock = Boolean((hovered || askOpen) && !dragging);
  const showTag = Boolean((!hasAdjacentBox && !showDock && coreState !== "standby") || (!hasAdjacentBox && !showDock && orbState.toast?.message) || coreState === "warning");
  const companionLook = orbState.companionLook || "jarvis";
  const tagText =
    orbState.toast?.message ||
    activity?.label ||
    (coreState === "speaking"
      ? "Vocalizing live"
      : coreState === "listening"
        ? "Listening..."
        : coreState === "thinking"
          ? "Thinking..."
          : orbState.sentinelLabel || "Always listening");

  useEffect(() => {
    refreshHitAtLastPointer();
  }, [hovered, askOpen, snipMode, snipAskOpen, Boolean(teachPick), activeAnnotations.length, showReplyCard, showActivityBox, showThoughtCapsule, showTag, refreshHitAtLastPointer]);

  return (
    <div className="pointer-events-none fixed inset-0 overflow-hidden bg-transparent select-none">
      {/* Screen Overlay Annotations ("Show Me How" glowing OCR rings & step labels) */}
      {activeAnnotations.length > 0 ? (
        <div className="pointer-events-none fixed inset-0 z-40">
          {activeAnnotations.map((m, idx) => {
            const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
            const left = Math.max(4, Math.round((m.x || 0) / dpr) - 6);
            const top = Math.max(4, Math.round((m.y || 0) / dpr) - 6);
            const width = Math.max(18, Math.round((m.w || 24) / dpr) + 12);
            const height = Math.max(18, Math.round((m.h || 20) / dpr) + 12);
            return (
              <div
                key={m.id || idx}
                style={{ left, top, width, height }}
                className="fixed animate-pulse border-2 border-[#78ffe2] bg-[#78ffe2]/10 shadow-[0_0_18px_rgba(120,255,226,0.55)]"
              >
                <span className="absolute -top-6 left-0 whitespace-nowrap border border-[#78ffe2] bg-[#051214]/95 px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.06em] text-[#78ffe2]">
                  {m.step ? `Step ${m.step}: ` : ""}
                  {m.label}
                </span>
              </div>
            );
          })}
          <button
            type="button"
            data-vortex-hit="true"
            onClick={() => setAnnotationsHidden(true)}
            style={{ "--bc": "#78ffe2", "--fill": "rgba(5, 18, 20, 0.96)" }}
            className="px px-sm px-btn pointer-events-auto fixed bottom-6 left-1/2 -translate-x-1/2 px-3.5 py-1.5 text-[11px] text-[#78ffe2]"
          >
            Clear Screen Guide ({activeAnnotations.length})
          </button>
        </div>
      ) : null}

      {/* Circle-to-Ask Screen Region Snip Overlay (Ctrl+Shift+A) */}
      {snipMode ? (
        <div
          data-vortex-hit="true"
          onPointerDown={(e) => {
            setPassThrough(true);
            snipDragRef.current = { sx: e.clientX, sy: e.clientY };
            setSnipPoints([[e.clientX, e.clientY]]);
            const nextRect = { x: e.clientX, y: e.clientY, w: 1, h: 1 };
            snipRectRef.current = nextRect;
            setSnipRect(nextRect);
            setSnipAskOpen(false);
          }}
          onPointerMove={(e) => {
            const d = snipDragRef.current;
            if (!d) return;
            setSnipPoints((pts) => [...pts.slice(-80), [e.clientX, e.clientY]]);
            setSnipRect((prev) => {
              const xs = [d.sx, e.clientX];
              const ys = [d.sy, e.clientY];
              if (prev && snipPoints.length > 4) {
                for (const p of snipPoints) {
                  xs.push(p[0]);
                  ys.push(p[1]);
                }
              }
              const x = Math.min(...xs);
              const y = Math.min(...ys);
              const updated = { x, y, w: Math.max(24, Math.max(...xs) - x), h: Math.max(24, Math.max(...ys) - y) };
              snipRectRef.current = updated;
              return updated;
            });
          }}
          onPointerUp={() => {
            if (!snipDragRef.current) return;
            snipDragRef.current = null;
            setSnipAskOpen(true);
            const phys = toPhysicalRect(snipRectRef.current);
            if (phys) {
              window.vortexDesktop?.sendOrbCommand?.({ type: "snip_region_active", rect: phys });
            }
            setTimeout(() => snipInputRef.current?.focus(), 40);
          }}
          className="pointer-events-auto fixed inset-0 z-50 cursor-crosshair bg-black/25"
        >
          <div className="fixed left-1/2 top-4 -translate-x-1/2 border border-[#78ffe2] bg-[#051214]/95 px-4 py-1.5 text-[11px] uppercase tracking-[0.08em] text-[#78ffe2]">
            Circle or drag over any screen area · Esc to cancel
          </div>
          {snipPoints.length > 1 ? (
            <svg className="pointer-events-none fixed inset-0 h-full w-full">
              <polyline
                fill="rgba(120,255,226,0.08)"
                stroke="#78ffe2"
                strokeWidth="3"
                strokeLinecap="round"
                strokeLinejoin="round"
                points={snipPoints.map((p) => `${p[0]},${p[1]}`).join(" ")}
              />
            </svg>
          ) : null}
          {snipRect ? (
            <div
              style={{ left: snipRect.x, top: snipRect.y, width: snipRect.w, height: snipRect.h }}
              className="pointer-events-none fixed border border-dashed border-[#78ffe2]"
            />
          ) : null}
          {snipAskOpen && snipRect ? (
            <form
              onSubmit={handleSubmitSnip}
              onPointerDown={(e) => e.stopPropagation()}
              style={{
                left: Math.min(window.innerWidth - 340, Math.max(16, snipRect.x)),
                top: Math.min(window.innerHeight - 64, snipRect.y + snipRect.h + 10),
                "--bc": "#78ffe2",
                "--fill": "rgba(5, 18, 20, 0.98)",
              }}
              className="px fixed flex w-[320px] items-center gap-2 p-2 shadow-xl"
            >
              <input
                ref={snipInputRef}
                value={snipQuestion}
                onChange={(e) => setSnipQuestion(e.target.value)}
                placeholder="Command or ask ('send him a hy', 'open this')..."
                className="min-w-0 flex-1 bg-transparent text-xs text-[#e8fffa] caret-[#78ffe2] outline-none placeholder:text-[#8ab8b0]"
              />
              <button
                type="submit"
                disabled={snipBusy}
                className="px px-sm px-btn px-btn-primary px-2.5 py-1 text-[10.5px]"
              >
                {snipBusy ? "..." : "Ask"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setSnipMode(false);
                  setSnipAskOpen(false);
                  setSnipRect(null);
                  snipRectRef.current = null;
                  setPassThrough(false);
                  window.vortexDesktop?.sendOrbCommand?.({ type: "snip_region_cleared" });
                }}
                className="p-1 text-[#8ab8b0] hover:text-[#ffb4a8]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </form>
          ) : null}
        </div>
      ) : null}

      {/* Teach-by-Clicking Transparent Crosshair Picker */}
      {teachPick ? (
        <div
          data-vortex-hit="true"
          onClick={(e) => {
            const goal = teachPick.goal || "";
            const clientX = e.clientX;
            const clientY = e.clientY;
            setTeachPick(null);
            setPassThrough(false);
            window.vortexDesktop?.completeTeachPick?.({
              cancelled: false,
              clientX,
              clientY,
              goal,
            });
          }}
          className="pointer-events-auto fixed inset-0 z-50 cursor-crosshair bg-black/15"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="fixed left-1/2 top-4 flex -translate-x-1/2 items-center gap-3 border border-[#78ffe2] bg-[#051214]/95 px-4 py-2 text-[11px] uppercase tracking-[0.08em] text-[#78ffe2] shadow-xl"
          >
            <Crosshair className="h-3.5 w-3.5 shrink-0" />
            <span>
              Click the target on screen to teach VORTEX
              {teachPick.goal ? `: "${teachPick.goal}"` : ""}
            </span>
            <button
              type="button"
              onClick={() => {
                setTeachPick(null);
                setPassThrough(false);
                window.vortexDesktop?.completeTeachPick?.({ cancelled: true });
              }}
              className="px px-sm px-btn px-btn-danger px-2 py-0.5 text-[10px]"
            >
              Esc · Cancel
            </button>
          </div>
          {(teachPick.candidates || []).slice(0, 6).map((c, idx) => {
            const box =
              c?.box ||
              (typeof c?.x === "number" && typeof c?.y === "number"
                ? {
                    x: Math.max(0, c.x - (c.w || 40) / 2),
                    y: Math.max(0, c.y - (c.h || 24) / 2),
                    w: c.w || 40,
                    h: c.h || 24,
                  }
                : null);
            if (!box) return null;
            const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
            const left = Math.max(4, Math.round((box.x || 0) / dpr) - 4);
            const top = Math.max(4, Math.round((box.y || 0) / dpr) - 4);
            const width = Math.max(18, Math.round((box.w || 24) / dpr) + 8);
            const height = Math.max(18, Math.round((box.h || 20) / dpr) + 8);
            return (
              <div
                key={idx}
                style={{ left, top, width, height }}
                className="pointer-events-none fixed border border-dashed border-[#ffd480] bg-[#ffd480]/10"
              >
                <span className="absolute -top-5 left-0 whitespace-nowrap bg-[#051214]/90 px-1.5 py-0.5 text-[9.5px] font-bold text-[#ffd480]">
                  #{idx + 1} {c.label || c.name || "Element"}
                </span>
              </div>
            );
          })}
        </div>
      ) : null}

      {/* Top HUD Notch Capsule Mode */}
      {capsuleMode ? (
        <div
          data-vortex-hit="true"
          onMouseEnter={() => setPassThrough(true)}
          onMouseLeave={() => setPassThrough(false)}
          style={{ "--bc": "#78ffe2", "--fill": "rgba(3, 12, 14, 0.96)" }}
          className="px px-sm pointer-events-auto fixed left-1/2 top-2 z-40 flex -translate-x-1/2 items-center gap-3 px-4 py-1.5 shadow-[0_12px_36px_rgba(0,0,0,0.75)]"
        >
          <VortexCoreCanvas look={companionLook} state={coreState} form={coreForm} glyph={coreGlyph} audioLevel={orbState.audioLevel || 0} size={30} interactive={false} />
          <div className="flex items-center gap-2 text-[11px] text-[#e8fffa]">
            <span className="px-led on" />
            <span className="max-w-[190px] truncate">{tagText}</span>
          </div>
          <LiveWaveformBars level={orbState.audioLevel || 0} active={orbState.alwaysOnMic} speaking={orbState.isSpeaking} bars={6} />
          <button
            type="button"
            onClick={() => {
              setCapsuleMode(false);
              setAskOpen(true);
              setPassThrough(true);
              window.vortexDesktop?.focusOrbWindow?.();
              setTimeout(() => askInputRef.current?.focus(), 40);
            }}
            aria-label="Ask from capsule"
            className="vortex-dock-btn h-6 w-6"
          >
            <MessageSquarePlus className="h-3 w-3" />
          </button>
          <button
            type="button"
            onClick={() => {
              setSnipMode(true);
              setPassThrough(true);
              window.vortexDesktop?.focusOrbWindow?.();
            }}
            aria-label="Circle to ask"
            className="vortex-dock-btn h-6 w-6"
          >
            <Crop className="h-3 w-3" />
          </button>
          <button
            type="button"
            onClick={() => setCapsuleMode(false)}
            aria-label="Undock capsule to floating orb"
            className="vortex-dock-btn primary h-6 w-6"
          >
            <PanelTop className="h-3 w-3" />
          </button>
        </div>
      ) : null}

      {/* Floating JARVIS Anchor Container animated via 60fps damped spring translate3d */}
      {!capsuleMode ? (
      <div
        ref={anchorRef}
        style={{
          left: 0,
          top: 0,
          transform: `translate3d(${Math.round(initialPos.x - ORB_RADIUS)}px, ${Math.round(initialPos.y - ORB_RADIUS)}px, 0)`,
          willChange: "transform",
        }}
        className="fixed z-30"
        onMouseEnter={enterHover}
        onMouseLeave={leaveHover}
      >
        {/* Dynamic Spawned Cards / Boxes beside the floating orb (placed cleanly toward roomier half) */}
        <div
          style={
            openLeft
              ? { right: ORB_RADIUS * 2 + 16, ...(openUp ? { bottom: 4 } : { top: 4 }) }
              : { left: ORB_RADIUS * 2 + 16, ...(openUp ? { bottom: 4 } : { top: 4 }) }
          }
          className="pointer-events-none absolute z-20 flex flex-col gap-2"
        >
          {/* 1. Stepped Thought / Listening Capsule with staggered pixel thought trail */}
          <AnimatePresence>
            {showThoughtCapsule ? (
              <motion.div
                key="thought-capsule"
                data-vortex-hit="true"
                initial={{ opacity: 0, scale: 0.88, x: openLeft ? 10 : -10 }}
                animate={{ opacity: 1, scale: 1, x: 0 }}
                exit={{ opacity: 0, scale: 0.9, x: openLeft ? 8 : -8 }}
                transition={{ duration: 0.22, ease: EASE_OUT }}
                className="pointer-events-auto relative flex items-center gap-2"
              >
                <div
                  style={{ "--bc": "#78ffe2", "--fill": "rgba(5, 18, 20, 0.96)" }}
                  className="px px-3.5 py-2 shadow-[0_12px_30px_rgba(0,0,0,0.55)]"
                >
                  <div className="flex items-center gap-2.5 whitespace-nowrap text-xs text-[#e8fffa]">
                    {coreState === "thinking" ? (
                      <>
                        <span className="inline-flex items-center gap-1.5">
                          {[0, 1, 2].map((i) => (
                            <span
                              key={i}
                              style={{ animationDelay: `${i * 0.16}s` }}
                              className="vortex-thought-dot inline-block h-[5px] w-[5px] bg-[#78ffe2]"
                            />
                          ))}
                        </span>
                        <span className="text-[11px] uppercase tracking-[0.08em] text-[#78ffe2]">
                          Thinking...
                        </span>
                      </>
                    ) : (
                      <>
                        <span className="px-led on" />
                        <LiveWaveformBars
                          level={orbState.audioLevel || 0}
                          active
                          bars={8}
                        />
                        <span className="text-[11px] text-[#78ffe2]">Listening...</span>
                      </>
                    )}
                  </div>
                </div>
                <div className={`flex flex-col gap-1 ${openLeft ? "" : "order-first"}`} aria-hidden="true">
                  <motion.span
                    animate={{ scale: [0.85, 1.15, 0.85], opacity: [0.6, 1, 0.6] }}
                    transition={{ duration: 1.4, repeat: Infinity }}
                    className="h-[6px] w-[6px] border border-[#78ffe2]/80 bg-[#051214]"
                  />
                  <motion.span
                    animate={{ scale: [0.85, 1.15, 0.85], opacity: [0.45, 0.9, 0.45] }}
                    transition={{ duration: 1.4, delay: 0.25, repeat: Infinity }}
                    className="ml-1.5 h-[4px] w-[4px] border border-[#78ffe2]/60 bg-[#051214]"
                  />
                </div>
              </motion.div>
            ) : null}
          </AnimatePresence>

          {/* 2. Searching / Tool Execution Step Box */}
          <AnimatePresence mode="popLayout">
            {showActivityBox ? (
              <div key="activity-box" data-vortex-hit="true" className="pointer-events-auto">
                <CommandActivityBox
                  activity={activity}
                  compact
                  onDismiss={() => window.vortexDesktop?.sendOrbCommand?.({ type: "dismiss_activity" })}
                />
              </div>
            ) : null}
          </AnimatePresence>

          {/* 3. Streaming / Answer Research Card Box */}
          <AnimatePresence>
            {showReplyCard ? (
              <motion.section
                key="reply-card"
                layout="position"
                data-vortex-hit="true"
                initial={{ opacity: 0, scale: 0.92, y: openUp ? 8 : -8 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.94, y: openUp ? 6 : -6 }}
                transition={{ duration: 0.24, ease: EASE_OUT }}
                onMouseEnter={() => {
                  setReplyHovered(true);
                  setPassThrough(true);
                }}
                onMouseLeave={() => setReplyHovered(false)}
                style={{ "--bc": "#4fbfa9", "--fill": "rgba(5, 18, 20, 0.97)" }}
                className="px pointer-events-auto relative w-[360px] max-w-[90vw] p-[2px] text-[#e8fffa] shadow-[0_14px_38px_rgba(0,0,0,0.6)]"
              >
                <span className="pointer-events-none absolute left-5 top-[1px] z-20 h-[1.5px] w-24 bg-white/55" />
                <div className="bg-[rgba(5,18,20,0.97)]">
                  <div className="flex items-center justify-between gap-2 border-b border-dashed border-[#12302e] bg-[#78ffe2]/[0.05] px-3 py-2">
                    <div className="flex items-center gap-2">
                      <span className={`px-led ${isStreaming ? "busy" : "on"}`} />
                      <span className="text-[10.5px] font-bold uppercase tracking-[0.1em] text-[#78ffe2]">
                        {isStreaming ? "VORTEX // STREAMING" : "VORTEX // RESPONSE"}
                      </span>
                    </div>
                    <div className="flex items-center gap-1">
                      {orbState.isSpeaking ? (
                        <button
                          type="button"
                          onClick={() => window.vortexDesktop?.sendOrbCommand?.("stop_speaking")}
                          title="Stop speaking"
                          className="px px-btn px-btn-danger p-1"
                        >
                          <VolumeX className="h-3 w-3" />
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => window.vortexDesktop?.focusMainWindow?.()}
                        title="Open full window"
                        className="px px-btn p-1 text-[#78ffe2]"
                      >
                        <Maximize2 className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setReplyOpen(false);
                          setSnipOutcome(null);
                        }}
                        title="Close card"
                        className="inline-flex h-5 w-5 items-center justify-center text-[#8ab8b0] hover:bg-[#0d2a2a] hover:text-[#e8fffa]"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                  <div
                    ref={replyScrollRef}
                    className="max-h-56 overflow-y-auto px-3.5 py-2.5 text-[12px] leading-6 text-[#dcfff6]"
                  >
                    <span className="whitespace-pre-wrap">{shownReplyText}</span>
                    {isStreaming ? (
                      <span
                        aria-hidden="true"
                        className="ml-1 inline-block h-3.5 w-[7px] animate-pulse bg-[#78ffe2] align-middle"
                      />
                    ) : null}
                    {shownDiagram ? <VisualDiagramCard diagram={shownDiagram} compact /> : null}
                  </div>
                  {activeConfirmation ? (
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-dashed border-[#3f2f12] bg-[#1b1407]/95 px-3 py-2 text-[11px]">
                      <span className="truncate text-[#ffd480]">
                        Confirm {activeConfirmation.tool_name === "circle_to_ask_action" ? "send" : activeConfirmation.tool_name || "action"}?
                      </span>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setSnipOutcome(null);
                            window.vortexDesktop?.sendOrbCommand?.({ type: "submit_prompt", text: "confirm" });
                          }}
                          className="px px-sm px-btn px-btn-primary px-2.5 py-0.5 text-[10px]"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setSnipOutcome(null);
                            window.vortexDesktop?.sendOrbCommand?.({ type: "submit_prompt", text: "cancel" });
                          }}
                          className="px px-sm px-btn px-btn-danger px-2.5 py-0.5 text-[10px]"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : null}
                  {!isStreaming && orbState.teachPending ? (
                    <div className="space-y-1.5 border-t border-dashed border-[#1d4a48] bg-[#041819]/95 px-3 py-2">
                      <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-[0.06em] text-[#78ffe2]">
                        <span>Teach VORTEX · {orbState.teachPending.app || "Screen"}</span>
                        <button
                          type="button"
                          onClick={() => {
                            setReplyOpen(false);
                            window.vortexDesktop?.sendOrbCommand?.({ type: "submit_prompt", text: "cancel" });
                          }}
                          className="text-[#8ab8b0] hover:text-[#ffb4a8]"
                        >
                          Skip
                        </button>
                      </div>
                      {Array.isArray(orbState.teachPending.candidates) && orbState.teachPending.candidates.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {orbState.teachPending.candidates.slice(0, 4).map((cand, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() =>
                                window.vortexDesktop?.sendOrbCommand?.({
                                  type: "submit_prompt",
                                  text: String(idx + 1),
                                })
                              }
                              className="px px-sm px-btn px-2 py-0.5 text-[10px] text-[#e8fffa]"
                            >
                              #{idx + 1} {cand.label || cand.name || "Target"}
                            </button>
                          ))}
                        </div>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => {
                          const tp = orbState.teachPending;
                          setReplyOpen(false);
                          window.vortexDesktop?.startTeachPick?.({
                            goal: tp?.goal || "",
                            candidates: tp?.candidates || [],
                          });
                        }}
                        className="px px-sm px-btn px-btn-primary inline-flex w-full items-center justify-center gap-1.5 px-2.5 py-1 text-[10.5px]"
                      >
                        <Crosshair className="h-3 w-3" />
                        Teach by Clicking on Screen
                      </button>
                    </div>
                  ) : null}
                </div>
              </motion.section>
            ) : null}
          </AnimatePresence>

          {/* 4. Beside-Sphere Inline Quick Ask-Bar (Ctrl+Shift+Space or tap sphere) */}
          <AnimatePresence>
            {askOpen ? (
              <motion.form
                key="ask-bar"
                data-vortex-hit="true"
                initial={{ opacity: 0, scale: 0.92, x: openLeft ? 10 : -10 }}
                animate={{ opacity: 1, scale: 1, x: 0 }}
                exit={{ opacity: 0, scale: 0.94, x: openLeft ? 8 : -8 }}
                transition={{ duration: 0.2, ease: EASE_OUT }}
                onSubmit={handleSubmitAsk}
                style={{ "--bc": "#78ffe2", "--fill": "rgba(5, 18, 20, 0.98)" }}
                className="px pointer-events-auto flex w-[320px] items-center gap-2 p-2 shadow-[0_12px_34px_rgba(0,0,0,0.65)]"
              >
                <span className="h-[6px] w-[6px] shrink-0 bg-[#78ffe2] shadow-[0_0_6px_#78ffe2]" />
                <input
                  ref={askInputRef}
                  type="text"
                  value={askText}
                  onChange={(e) => setAskText(e.target.value)}
                  placeholder="Ask or command VORTEX..."
                  className="min-w-0 flex-1 bg-transparent text-xs text-[#e8fffa] caret-[#78ffe2] outline-none placeholder:text-[#8ab8b0]"
                />
                <button
                  type="submit"
                  disabled={!askText.trim()}
                  className="px px-btn px-btn-primary inline-flex h-7 w-7 items-center justify-center p-0"
                  title="Send command"
                >
                  <ArrowUp className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAskOpen(false);
                    setPassThrough(false);
                  }}
                  className="inline-flex h-6 w-6 items-center justify-center text-[#8ab8b0] hover:text-[#ffb4a8]"
                  title="Close"
                >
                  <X className="h-3 w-3" />
                </button>
              </motion.form>
            ) : null}
          </AnimatePresence>
        </div>

        {/* The Floating Morphing JARVIS Object itself */}
        <div
          data-vortex-hit="true"
          onPointerDown={(e) => {
            if (e.button !== 0 || e.target.closest("button")) return;
            dragRef.current = {
              startX: e.clientX,
              startY: e.clientY,
              origX: targetPosRef.current.x,
              origY: targetPosRef.current.y,
              lastPos: targetPosRef.current,
              moved: false,
            };
          }}
          className="pointer-events-auto relative flex cursor-grab flex-col items-center active:cursor-grabbing"
        >
          {/* Task Tag flips neatly above when orb rests near bottom edge (yields cleanly while hover dock is open) */}
          <AnimatePresence>
            {showTag && nearBottomEdge ? (
              <motion.div
                key="tag-top"
                initial={{ opacity: 0, y: 4, scale: 0.94 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 4, scale: 0.94 }}
                transition={{ duration: 0.18, ease: EASE_OUT }}
                style={{
                  "--bc": coreState === "warning" ? "#ffb4a8" : "#2f7c74",
                  "--fill": "rgba(5, 18, 20, 0.94)",
                }}
                className={`px pointer-events-none absolute bottom-full mb-2 inline-flex max-w-[210px] items-center gap-1.5 px-2.5 py-1 text-[10px] uppercase tracking-[0.06em] text-[#dcfff6] shadow-md ${
                  nearRightEdge ? "right-0" : "left-1/2 -translate-x-1/2"
                }`}
              >
                <span
                  className={`px-led ${
                    coreState === "warning"
                      ? "danger"
                      : coreState === "thinking" || coreState === "speaking"
                        ? "busy"
                        : "on"
                  }`}
                />
                <span className="truncate whitespace-nowrap">{tagText}</span>
              </motion.div>
            ) : null}
          </AnimatePresence>

          {/* Fixed-Anchor Smooth Hover Dock (zero orb layout shift & continuous hover bridge) */}
          <AnimatePresence>
            {showDock ? (
              <motion.div
                key="hover-dock"
                data-vortex-hit="true"
                initial={{ opacity: 0, scale: 0.9, y: nearBottomEdge || openUp ? 6 : -6 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.92, y: nearBottomEdge || openUp ? 5 : -5 }}
                transition={{ type: "spring", stiffness: 460, damping: 32, mass: 0.65 }}
                className={`pointer-events-auto absolute z-40 flex flex-col ${
                  nearRightEdge ? "items-end right-0" : "items-center left-1/2 -translate-x-1/2"
                } ${nearBottomEdge || openUp ? "bottom-full pb-2.5" : "top-full pt-2.5"}`}
              >
                <div
                  style={{ "--bc": "#4fbfa9", "--fill": "rgba(5, 18, 20, 0.96)" }}
                  className="px px-sm flex flex-col items-center gap-1 px-2 py-1.5 shadow-[0_14px_34px_rgba(0,0,0,0.68)]"
                >
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setAskOpen((v) => !v);
                        setPassThrough(true);
                        window.vortexDesktop?.focusOrbWindow?.();
                        setTimeout(() => askInputRef.current?.focus(), 40);
                      }}
                      onMouseEnter={() => setDockHint("Ask VORTEX (Ctrl+Shift+Space)")}
                      onMouseLeave={() => setDockHint("")}
                      aria-label="Ask VORTEX"
                      className={`vortex-dock-btn h-7 w-7 ${askOpen ? "primary" : ""}`}
                    >
                      <MessageSquarePlus className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => window.vortexDesktop?.sendOrbCommand?.("toggle_mic")}
                      onMouseEnter={() => setDockHint(orbState.alwaysOnMic ? "Mute Mic" : "Unmute Mic")}
                      onMouseLeave={() => setDockHint("")}
                      aria-label={orbState.alwaysOnMic ? "Mute mic" : "Unmute mic"}
                      className={`vortex-dock-btn h-7 w-7 ${orbState.alwaysOnMic ? "active" : ""}`}
                    >
                      {orbState.alwaysOnMic ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5" />}
                    </button>
                    <button
                      type="button"
                      onClick={() => window.vortexDesktop?.sendOrbCommand?.("whats_on_screen")}
                      onMouseEnter={() => setDockHint("Inspect Screen")}
                      onMouseLeave={() => setDockHint("")}
                      aria-label="Inspect what's on screen"
                      className="vortex-dock-btn h-7 w-7"
                    >
                      <Eye className="h-3.5 w-3.5" />
                    </button>
                    {orbState.isSpeaking ? (
                      <button
                        type="button"
                        onClick={() => window.vortexDesktop?.sendOrbCommand?.("stop_speaking")}
                        onMouseEnter={() => setDockHint("Stop Speaking")}
                        onMouseLeave={() => setDockHint("")}
                        aria-label="Stop speaking"
                        className="vortex-dock-btn danger h-7 w-7"
                      >
                        <VolumeX className="h-3.5 w-3.5" />
                      </button>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => {
                        setSnipMode(true);
                        setPassThrough(true);
                        window.vortexDesktop?.focusOrbWindow?.();
                      }}
                      onMouseEnter={() => setDockHint("Circle-to-Ask (Ctrl+Shift+A)")}
                      onMouseLeave={() => setDockHint("")}
                      aria-label="Circle to ask screen region"
                      className="vortex-dock-btn h-7 w-7"
                    >
                      <Crop className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setCapsuleMode(true)}
                      onMouseEnter={() => setDockHint("Dock Top HUD Capsule")}
                      onMouseLeave={() => setDockHint("")}
                      aria-label="Dock top capsule"
                      className="vortex-dock-btn h-7 w-7"
                    >
                      <PanelTop className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => window.vortexDesktop?.focusMainWindow?.()}
                      onMouseEnter={() => setDockHint("Open Workspace")}
                      onMouseLeave={() => setDockHint("")}
                      aria-label="Open VORTEX Workspace"
                      className="vortex-dock-btn primary h-7 w-7"
                    >
                      <Maximize2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="whitespace-nowrap px-0.5 text-[9.5px] font-medium uppercase tracking-[0.09em] text-[#8ab8b0]">
                    {dockHint || "Click to ask · Drag to move"}
                  </div>
                </div>
              </motion.div>
            ) : null}
          </AnimatePresence>

          {/* Floating levitation + damped hover scale + velocity tilt + phosphor halo */}
          <div className={dragging ? "" : "vortex-orb-float"}>
            <div
              ref={orbShellRef}
              className="relative flex items-center justify-center rounded-full p-1 will-change-transform"
            >
              <span
                aria-hidden="true"
                className={`pointer-events-none absolute inset-0 rounded-full transition-all duration-300 ease-out ${
                  hovered || dragging || askOpen
                    ? "scale-105 bg-[radial-gradient(closest-side,rgba(120,255,226,0.22),rgba(16,66,64,0.34)_68%,transparent)] opacity-100 ring-1 ring-[#78ffe2]/35"
                    : "scale-95 bg-[radial-gradient(closest-side,rgba(5,18,20,0.82),rgba(5,18,20,0.42)_72%,transparent)] opacity-90 ring-1 ring-transparent"
                }`}
              />
              <VortexCoreCanvas
                look={companionLook}
                state={coreState}
                form={coreForm}
                glyph={coreGlyph}
                hovered={hovered && !dragging}
                audioLevel={orbState.audioLevel || 0}
                size={68}
              />
            </div>
          </div>

          {/* Dashed circular HUD floor shadow */}
          <motion.div
            animate={
              dragging
                ? { scale: 0.85, opacity: 0.4 }
                : hovered
                  ? { scale: 1.08, opacity: 0.95 }
                  : { scale: [0.96, 1.04, 0.96], opacity: [0.65, 0.92, 0.65] }
            }
            transition={dragging || hovered ? { duration: 0.22, ease: EASE_OUT } : { duration: 3.6, repeat: Infinity, ease: "easeInOut" }}
            className="-mt-1 h-2.5 w-14 rounded-[50%] border border-dashed border-[#78ffe2]/35 bg-[radial-gradient(closest-side,rgba(120,255,226,0.16),transparent)]"
          />

          {/* Compact Roamies Task Tag below orb (fixed-positioned so orb never shifts) */}
          <AnimatePresence>
            {showTag && !nearBottomEdge ? (
              <motion.div
                key="tag-bottom"
                initial={{ opacity: 0, y: -4, scale: 0.94 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: -4, scale: 0.94 }}
                transition={{ duration: 0.18, ease: EASE_OUT }}
                style={{
                  "--bc": coreState === "warning" ? "#ffb4a8" : "#2f7c74",
                  "--fill": "rgba(5, 18, 20, 0.94)",
                }}
                className={`px pointer-events-none absolute top-full mt-2 inline-flex max-w-[210px] items-center gap-1.5 px-2.5 py-1 text-[10px] uppercase tracking-[0.06em] text-[#dcfff6] shadow-md ${
                  nearRightEdge ? "right-0" : "left-1/2 -translate-x-1/2"
                }`}
              >
                <span
                  className={`px-led ${
                    coreState === "warning"
                      ? "danger"
                      : coreState === "thinking" || coreState === "speaking"
                        ? "busy"
                        : "on"
                  }`}
                />
                <span className="truncate whitespace-nowrap">{tagText}</span>
              </motion.div>
            ) : null}
          </AnimatePresence>
        </div>
      </div>
      ) : null}
    </div>
  );
}
