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
        <div className="vortex-led-bg flex h-screen w-screen flex-col items-center justify-center p-6 text-center text-[#e8fffa]">
          <div className="px px-panel crt-on max-w-md p-6 shadow-xl">
            <h2 className="font-display text-lg font-black uppercase tracking-[0.08em] text-[#ffb4a8]">
              VORTEX Interface Recovered
            </h2>
            <p className="mt-2 text-xs text-[#8ab8b0]">{String(this.state.error?.message || this.state.error)}</p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="px px-btn px-btn-primary mt-4 px-4 py-2 text-xs"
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
