import { useEffect, useRef, useState } from "react";
import { Camera } from "lucide-react";
import { getCameraFrameUrl } from "@/services/securityService";

/**
 * Low-latency bounded webcam feed component.
 * Uses single-in-flight frame fetches with AbortController teardown instead of
 * endless HTTP/1.1 MJPEG streams that saturate Chromium's 6-socket limit.
 */
export default function CameraFeed({
  active = true,
  overlay = true,
  alt = "Live camera feed",
  fps = 16,
  className = "h-full w-full object-cover",
  emptyTitle = "Initializing camera preview...",
  emptySubtitle = "",
}) {
  const [frameSrc, setFrameSrc] = useState("");
  const [hasError, setHasError] = useState(false);
  const objectUrlRef = useRef("");

  useEffect(() => {
    if (!active) return undefined;

    let cancelled = false;
    let controller = null;
    let timerId = null;
    const intervalMs = Math.max(45, Math.round(1000 / Math.max(1, fps)));

    const pullNextFrame = async () => {
      if (cancelled) return;
      const started = performance.now();
      let errored = false;
      let waitingForCam = false;
      controller = new AbortController();

      try {
        const res = await fetch(getCameraFrameUrl(overlay), {
          method: "GET",
          cache: "no-store",
          signal: controller.signal,
        });

        if (cancelled) return;

        if (res.status === 200) {
          const blob = await res.blob();
          const isValidImage = !blob.type || blob.type.startsWith("image/");
          if (!cancelled && blob.size > 0 && isValidImage) {
            const nextUrl = URL.createObjectURL(blob);
            const prevUrl = objectUrlRef.current;
            objectUrlRef.current = nextUrl;
            setFrameSrc(nextUrl);
            setHasError(false);
            if (prevUrl) {
              setTimeout(() => URL.revokeObjectURL(prevUrl), 120);
            }
          } else if (!cancelled && !isValidImage) {
            errored = true;
            setFrameSrc("");
            setHasError(true);
          }
        } else if (res.status === 204) {
          waitingForCam = true;
        } else {
          errored = true;
          setHasError(true);
        }
      } catch (err) {
        if (err?.name !== "AbortError" && !cancelled) {
          errored = true;
          setHasError(true);
        }
      }

      if (cancelled) return;
      const elapsed = performance.now() - started;
      const waitMs = errored
        ? 300
        : waitingForCam
          ? 140
          : Math.max(12, intervalMs - elapsed);
      timerId = setTimeout(pullNextFrame, waitMs);
    };

    pullNextFrame();

    return () => {
      cancelled = true;
      if (timerId) clearTimeout(timerId);
      controller?.abort();
      if (objectUrlRef.current) {
        URL.revokeObjectURL(objectUrlRef.current);
        objectUrlRef.current = "";
      }
    };
  }, [active, overlay, fps]);

  if (frameSrc && !hasError) {
    return (
      <img
        src={frameSrc}
        alt={alt}
        className={className}
        onError={() => {
          setFrameSrc("");
          setHasError(true);
        }}
      />
    );
  }

  return (
    <div className="flex h-full w-full flex-col items-center justify-center gap-2 px-4 text-center text-slate-400">
      <Camera className="h-8 w-8 text-amber-300/80" />
      <span className="text-xs sm:text-sm">{hasError ? emptySubtitle || emptyTitle : emptyTitle}</span>
    </div>
  );
}
