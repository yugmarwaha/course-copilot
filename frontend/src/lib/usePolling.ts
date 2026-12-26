import { useEffect } from "react";

// The page owns the initial load. Pause while hidden and catch up on return.
export function usePolling(refresh: () => Promise<void>, delay = 5000) {
  useEffect(() => {
    let stopped = false;
    let running = false;
    let timer: ReturnType<typeof setTimeout>;
    function schedule() {
      if (!stopped && !document.hidden) timer = setTimeout(check, delay);
    }
    async function check() {
      clearTimeout(timer);
      if (running || stopped || document.hidden) return;
      running = true;
      try {
        await refresh();
      } finally {
        running = false;
        schedule();
      }
    }
    schedule();
    document.addEventListener("visibilitychange", check);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [refresh, delay]);
}
