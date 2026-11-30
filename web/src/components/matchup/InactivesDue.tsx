"use client";

import { useNow } from "@/lib/useNow";

/**
 * The inactives line before any list is in. The build wrote "due at"; once the clock
 * passes the deadline (the next build may be minutes away) it says the lists are late
 * rather than still due, and after kickoff that none was read.
 */
export function InactivesDue({ due, dueAt, kickoff }: { due: string; dueAt: number; kickoff: number }) {
  const now = useNow();
  if (now === null || now < dueAt) return <>Inactives due {due}. Until then the injury report decides.</>;
  if (now < kickoff) return <>Inactives were due {due} and are not in yet. Until they are, the injury report decides.</>;
  return <>No inactive lists were read for this game before kickoff. The injury report decides until the final.</>;
}
