"use client";

import { useEffect, useState } from "react";

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
/** How often an open tab asks whether a newer build is out. The file is under 1 KB. */
const EVERY_MS = 3 * 60 * 1000;

/**
 * A pill that offers a reload once a newer build is published. Each build writes its
 * stamp to /data/totals.json; on a game day the site rebuilds whenever an inactive
 * list moves, so a page left open on Sunday morning would otherwise go stale.
 * It checks on load, every few minutes while the tab is visible, and when the reader
 * comes back to the tab.
 */
export function UpdatePill({ builtAt }: { builtAt: string }) {
  const [newer, setNewer] = useState(false);

  useEffect(() => {
    let stopped = false;
    const check = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const res = await fetch(`${BASE}/data/totals.json`, { cache: "no-store" });
        if (!res.ok) return;
        const { generated_at } = (await res.json()) as { generated_at?: string };
        if (!stopped && generated_at && generated_at > builtAt) setNewer(true);
      } catch {
        // offline or a deploy in flight: try again on the next tick
      }
    };
    // Once on load too: a cached page (GitHub Pages keeps HTML for minutes) may already be behind.
    void check();
    const id = window.setInterval(check, EVERY_MS);
    document.addEventListener("visibilitychange", check);
    return () => {
      stopped = true;
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", check);
    };
  }, [builtAt]);

  if (!newer) return null;
  return (
    <div
      role="status"
      className="fixed inset-x-0 bottom-[calc(4.25rem+env(safe-area-inset-bottom))] z-40 flex justify-center px-4 sm:bottom-6"
    >
      <button
        type="button"
        onClick={() => window.location.reload()}
        className="flex items-center gap-2 rounded-full border border-line-2 bg-ink px-4 py-2 text-[13px] font-medium text-bg shadow-[0_8px_24px_-10px_rgb(17_24_39/0.5)]"
      >
        New inactives or statuses posted
        <span className="rounded-full bg-accent px-2 py-0.5 text-xs font-semibold text-accent-ink">Refresh</span>
      </button>
    </div>
  );
}
