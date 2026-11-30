"use client";

import { useEffect, useState } from "react";

/**
 * The time now, ticking every `everyMs`. Null on the server and in the first render, so
 * the page hydrates with what the build wrote and changes only once it is in the browser.
 */
export function useNow(everyMs = 60_000): number | null {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(id);
  }, [everyMs]);
  return now;
}
