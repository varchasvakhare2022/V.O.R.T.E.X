import { useEffect, useState } from "react";
import DesktopChatPage from "@/pages/DesktopChatPage";
import FloatingOrbOverlay from "@/components/FloatingOrbOverlay";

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

  return orbMode ? <FloatingOrbOverlay /> : <DesktopChatPage />;
}
