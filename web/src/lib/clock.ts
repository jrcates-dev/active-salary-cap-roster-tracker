/**
 * The site is built a few times a day, but a game kicks off and inactive deadlines
 * pass between builds. These helpers let a page work out, in the browser, where a game
 * stands right now.
 */

/** How long after kickoff a game still reads "In progress" before the final is due. */
export const GAME_LENGTH_MS = 4 * 60 * 60 * 1000;

/** Teams post inactives 90 minutes before kickoff. */
export const INACTIVES_LEAD_MS = 90 * 60 * 1000;

/**
 * Kickoff as a moment, from the schedule's Eastern date and 24-hour time, or null
 * without a time. Eastern is UTC-5 in winter and UTC-4 in summer; the guess that reads
 * back as the right Eastern hour is the one.
 */
export function kickoffAt(gameday: string, gametime: string | null): number | null {
  if (!gametime) return null;
  const [y, mo, d] = gameday.split("-").map(Number);
  const [h, mi] = gametime.split(":").map(Number);
  if ([y, mo, d, h, mi].some((n) => Number.isNaN(n))) return null;
  for (const offset of [5, 4]) {
    const at = Date.UTC(y, mo - 1, d, h + offset, mi);
    const hour = Number(new Intl.DateTimeFormat("en-US", { hour: "numeric", hourCycle: "h23", timeZone: "America/New_York" }).format(at));
    if (hour === h) return at;
  }
  return Date.UTC(y, mo - 1, d, h + 5, mi);
}

/** Where a game not yet final stands at a moment. */
export function gamePhase(kickoff: number | null, now: number | null): "scheduled" | "live" | "awaiting" {
  if (kickoff === null || now === null || now < kickoff) return "scheduled";
  return now < kickoff + GAME_LENGTH_MS ? "live" : "awaiting";
}

export const PHASE_LABEL = { live: "In progress", awaiting: "Final score pending" } as const;
