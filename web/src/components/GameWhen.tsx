"use client";

import { gamePhase, PHASE_LABEL } from "@/lib/clock";
import { useNow } from "@/lib/useNow";

/**
 * "Final", the kickoff, or, once the clock passes kickoff without a final score,
 * "In progress" and then "Final score pending". The build writes the kickoff; the
 * browser moves it on.
 */
export function GameWhen({ final, label, kickoff }: { final: boolean; label: string; kickoff: number | null }) {
  const now = useNow();
  if (final) return <>Final</>;
  const phase = gamePhase(kickoff, now);
  return <>{phase === "scheduled" ? label : PHASE_LABEL[phase]}</>;
}
