import { gameEdges, PAIRS, type Edge } from "./matchup";
import type { Game, Snapshot, TeamResult } from "./types";

/**
 * What happened on the field, set against the money edges. Each matchup row has one
 * measure for the offense in it, read against the league's rate for the season:
 *
 *   line of scrimmage            sacks per dropback (lower is better for the offense)
 *   pass catchers vs coverage    yards per target
 *   backfield vs linebackers     yards per carry, every run
 *   quarterback vs pass defense  EPA per dropback
 *
 * A row "held up" when the side with the higher league rank in money did better than
 * the league rate: the offense beat it, or the defense held the offense under it.
 */

/** Counts that pool across games: a team's game, or many games summed. */
export type Counts = Pick<TeamResult, "dropbacks" | "sacks" | "qb_hits" | "carries" | "rush_yards" | "targets" | "rec_yards" | "pass_epa">;

const ZERO: Counts = { dropbacks: 0, sacks: 0, qb_hits: 0, carries: 0, rush_yards: 0, targets: 0, rec_yards: 0, pass_epa: 0 };

export function pool(rows: Counts[]): Counts {
  const out = { ...ZERO };
  for (const r of rows) for (const k of Object.keys(ZERO) as (keyof Counts)[]) out[k] += r[k];
  return out;
}

export interface Measure {
  /** The pair key this measure reads (`PAIRS[].key`). */
  key: string;
  /** "Sack rate", for a column head. */
  name: string;
  /** True when a lower figure is better for the offense. */
  lowerIsBetter: boolean;
  /** The rate, or null when nothing was attempted. */
  rate: (c: Counts) => number | null;
  /** The rate as text: "6.8%", "4.4 a carry". */
  fmt: (v: number) => string;
  /** The rate alone, for a table under the measure's name: "6.8%", "4.4". */
  short: (v: number) => string;
  /** The counts behind it: "2 sacks, 6 QB hits on 38 dropbacks". */
  detail: (c: Counts) => string;
}

const per = (n: number, d: number) => (d > 0 ? n / d : null);
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const MEASURES: Record<string, Measure> = {
  trenches: {
    key: "trenches",
    name: "Sack rate",
    lowerIsBetter: true,
    rate: (c) => per(c.sacks, c.dropbacks),
    fmt: (v) => `${(v * 100).toFixed(1)}%`,
    short: (v) => `${(v * 100).toFixed(1)}%`,
    detail: (c) => `${plural(c.sacks, "sack")}, ${plural(c.qb_hits, "QB hit")} on ${plural(c.dropbacks, "dropback")}`,
  },
  coverage: {
    key: "coverage",
    name: "Yards per target",
    lowerIsBetter: false,
    rate: (c) => per(c.rec_yards, c.targets),
    fmt: (v) => `${v.toFixed(1)} a target`,
    short: (v) => v.toFixed(1),
    detail: (c) => `${plural(c.rec_yards, "yard")} on ${plural(c.targets, "target")}`,
  },
  run: {
    key: "run",
    name: "Yards per carry",
    lowerIsBetter: false,
    rate: (c) => per(c.rush_yards, c.carries),
    fmt: (v) => `${v.toFixed(1)} a carry`,
    short: (v) => v.toFixed(1),
    detail: (c) => `${plural(c.rush_yards, "yard")} on ${plural(c.carries, "carry", "carries")}`,
  },
  passgame: {
    key: "passgame",
    name: "EPA per dropback",
    lowerIsBetter: false,
    rate: (c) => per(c.pass_epa, c.dropbacks),
    fmt: (v) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)} EPA a dropback`,
    short: (v) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}`,
    detail: (c) => `${c.pass_epa >= 0 ? "+" : "−"}${Math.abs(c.pass_epa).toFixed(1)} EPA on ${plural(c.dropbacks, "dropback")}`,
  },
};

const leagueCache = new WeakMap<Snapshot, Counts>();

/** Every offense's counts this season, pooled: the league rates each game is read against. */
export function leagueCounts(s: Snapshot): Counts {
  let hit = leagueCache.get(s);
  if (!hit) leagueCache.set(s, (hit = pool(s.results)));
  return hit;
}

/** One offense's line in one game, or undefined before the stats are in. */
export function resultFor(s: Snapshot, game: Pick<Game, "game_id">, offTeam: string): TeamResult | undefined {
  return s.results.find((r) => r.game_id === game.game_id && r.team === offTeam);
}

/** Did the offense do better than the league rate on this measure? Null without a rate. */
export function offenseBeat(m: Measure, c: Counts, league: Counts): boolean | null {
  const v = m.rate(c);
  const avg = m.rate(league);
  if (v === null || avg === null) return null;
  return m.lowerIsBetter ? v < avg : v > avg;
}

/** Did the side with more money (by league rank) win its row? Null without the stats. */
export function edgeHeld(e: Edge, c: Counts, league: Counts): boolean | null {
  const beat = offenseBeat(MEASURES[e.pair.key], c, league);
  return beat === null ? null : beat === (e.favors === "off");
}

/** An edge is "big" when the two sides sit this many places apart in league rank. */
export const BIG_GAP = 10;

export const rankGap = (e: Edge) => Math.abs(e.offRank - e.defRank);

export interface ScoreRow {
  key: string;
  label: string;
  measure: Measure;
  /** Rows with a rank gap of BIG_GAP or more, and how many the favored side won. */
  big: number;
  bigHeld: number;
  /** Every row, as the baseline. */
  all: number;
  allHeld: number;
  /** The offense's pooled counts in big edges, by which side the money favored. */
  offFavored: Counts;
  defFavored: Counts;
  offFavoredGames: number;
  defFavoredGames: number;
}

export interface Scorecard {
  games: number;
  throughWeek: number | null;
  rows: ScoreRow[];
  league: Counts;
}

const cardCache = new WeakMap<Snapshot, Scorecard>();

/**
 * The season so far: every finished game with stats, each judged on its own week's
 * starters (`gameEdges` with the game's week), every row of both halves.
 */
export function scorecard(s: Snapshot): Scorecard {
  const hit = cardCache.get(s);
  if (hit) return hit;
  const league = leagueCounts(s);
  const byGame = new Map<string, TeamResult[]>();
  for (const r of s.results) byGame.set(r.game_id, [...(byGame.get(r.game_id) ?? []), r]);
  const rows: ScoreRow[] = PAIRS.map((p) => ({
    key: p.key,
    label: p.label,
    measure: MEASURES[p.key],
    big: 0,
    bigHeld: 0,
    all: 0,
    allHeld: 0,
    offFavored: { ...ZERO },
    defFavored: { ...ZERO },
    offFavoredGames: 0,
    defFavoredGames: 0,
  }));
  const rowOf = Object.fromEntries(rows.map((r) => [r.key, r]));
  let games = 0;
  let throughWeek: number | null = null;
  for (const g of s.games) {
    const lines = byGame.get(g.game_id);
    if (!lines || lines.length < 2 || g.away_score === null || g.home_score === null) continue;
    games += 1;
    throughWeek = Math.max(throughWeek ?? 0, g.week);
    for (const e of gameEdges(s, g.away_team, g.home_team, "starters", g.week)) {
      const c = lines.find((r) => r.team === e.offTeam);
      if (!c) continue;
      const held = edgeHeld(e, c, league);
      if (held === null) continue;
      const row = rowOf[e.pair.key];
      row.all += 1;
      if (held) row.allHeld += 1;
      if (rankGap(e) < BIG_GAP) continue;
      row.big += 1;
      if (held) row.bigHeld += 1;
      if (e.favors === "off") {
        row.offFavored = pool([row.offFavored, c]);
        row.offFavoredGames += 1;
      } else {
        row.defFavored = pool([row.defFavored, c]);
        row.defFavoredGames += 1;
      }
    }
  }
  const out = { games, throughWeek, rows, league };
  cardCache.set(s, out);
  return out;
}

/** "58%", or a dash with nothing to count. */
export function share(n: number, d: number): string {
  return d > 0 ? `${Math.round((n / d) * 100)}%` : "–";
}
