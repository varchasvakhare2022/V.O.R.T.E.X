import React, { useEffect, useState } from "react";
import DesktopChatPage from "@/pages/DesktopChatPage";
import FloatingOrbOverlay from "@/components/FloatingOrbOverlay";

class UIErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex h-screen w-screen flex-col items-center justify-center bg-[#030712] p-6 text-center text-slate-200">
          <div className="max-w-md rounded-2xl border border-rose-400/35 bg-slate-900/90 p-5 shadow-xl">
            <h2 className="text-base font-semibold text-rose-300">VORTEX Interface Recovered</h2>
            <p className="mt-2 text-xs text-slate-400">{String(this.state.error?.message || this.state.error)}</p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-4 rounded-lg border border-cyan-400/40 bg-cyan-500/20 px-4 py-1.5 text-xs font-medium text-cyan-100 hover:bg-cyan-500/30"
            >
              Reload VORTEX
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function isOrbRoute() {
  if (typeof window === "undefined") return false;
  return window.location.hash.startsWith("#/orb") || window.location.hash === "#orb";
}

export default function App() {
  const [orbMode, setOrbMode] = useState(isOrbRoute);

  useEffect(() => {
    const syncRoute = () => setOrbMode(isOrbRoute());
    window.addEventListener("hashchange", syncRoute);
    return () => window.removeEventListener("hashchange", syncRoute);
  }, []);

  return (
    <UIErrorBoundary>
      {orbMode ? <FloatingOrbOverlay /> : <DesktopChatPage />}
    </UIErrorBoundary>
  );
}
