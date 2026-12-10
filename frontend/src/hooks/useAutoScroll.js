import { useEffect } from "react";

export function useAutoScroll(ref, dependency, scrollToBottom = true) {
  useEffect(() => {
    if (!ref.current) return;
    ref.current.scrollTop = scrollToBottom ? ref.current.scrollHeight : 0;
  }, [ref, dependency, scrollToBottom]);
}
