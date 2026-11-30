import { playerSlice } from "./availability";
import { ordinal } from "./format";
import type { HistoryGroup, Snapshot } from "./types";

/**
 * Position-group matchups: each offensive group set against the defensive groups it
 * plays against (PLAN.md, "Head-to-head matchup").
 */
export interface Pair {
  key: string;
  label: string;
  off: string[];
  def: string[];
  offLabel: string;
  defLabel: string;
  /** Two or three characters for a card, so an edge fits one line: "OL", "DL", "RBs". */
  offShort: string;
  defShort: string;
}

export const PAIRS: Pair[] = [
  {
    key: "trenches",
    label: "Line of scrimmage",
    off: ["OL"],
    def: ["IDL", "EDGE"],
    offLabel: "offensive line",
    defLabel: "defensive front",
    offShort: "OL",
    defShort: "DL",
  },
  {
    key: "coverage",
    label: "Pass catchers vs coverage",
    off: ["WR", "TE"],
    def: ["CB", "S"],
    offLabel: "receivers and tight ends",
    defLabel: "secondary",
    offShort: "WRs",
    defShort: "DBs",
  },
  {
    key: "run",
    label: "Backfield vs linebackers",
    off: ["RB"],
    def: ["LB"],
    offLabel: "running backs",
    defLabel: "linebackers",
    offShort: "RBs",
    defShort: "LBs",
  },
  {
    key: "passgame",
    label: "Quarterback vs pass defense",
    off: ["QB"],
    def: ["EDGE", "CB", "S"],
    offLabel: "quarterbacks",
    defLabel: "pass rush and secondary",
    offShort: "QB",
    defShort: "pass defense",
  },
];

/**
 * What a matchup compares: the depth chart's starters who are on the field (the
 * default), every dollar on the field, or the group's full investment.
 */
export type MatchupMode = "starters" | "field" | "full";
export const MATCHUP_MODES: MatchupMode[] = ["starters", "field", "full"];
export const isMatchupMode = (v: unknown): v is MatchupMode => MATCHUP_MODES.includes(v as MatchupMode);

export interface GroupMoney {
  /** Every dollar in the group except the practice squad, which never suits up for the matchup. */
  total: number;
  active: number;
  questionable: number;
  /** Out: this week's absences plus reserve lists with a way back. */
  out: number;
  /** The part of `out` on a reserve list. */
  reserve: number;
  year: number;
  /** Practice squad money, kept for reference but left out of `total` and the bars. */
  unknown: number;
  /** Money expected on the field: active plus questionable (counted until ruled out). */
  field: number;
}

export function groupMoney(s: Snapshot, team: string, codes: string[]): GroupMoney {
  const m: GroupMoney = {
    total: 0,
    active: 0,
    questionable: 0,
    out: 0,
    reserve: 0,
    year: 0,
    unknown: 0,
    field: 0,
  };
  for (const r of s.rollup) {
    if (r.team !== team || r.level !== "group" || !codes.includes(r.position_group)) continue;
    m.total += r.cap_total - r.cap_unknown;
    m.active += r.cap_active;
    m.questionable += r.cap_questionable;
    m.out += (r.cap_inactive_week ?? 0) + (r.cap_inactive_season ?? 0);
    m.reserve += r.cap_inactive_season ?? 0;
    m.year += r.cap_inactive_year ?? 0;
    m.unknown += r.cap_unknown;
  }
  m.field = m.active + m.questionable;
  return m;
}

/**
 * The same money for the depth chart's starters only (the 11 on offense, the base
 * defense plus the nickel back, K, P, LS). A starter who is out shows as out, and his
 * place on the field goes to the next man up: the group's best-paid player on the field
 * who is not a starter. So a team whose starting quarterback is out still fields a
 * quarterback, at his backup's price.
 */
export function starterMoney(s: Snapshot, team: string, codes: string[]): GroupMoney {
  const m: GroupMoney = { total: 0, active: 0, questionable: 0, out: 0, reserve: 0, year: 0, unknown: 0, field: 0 };
  for (const code of codes) {
    const group = s.players.filter((p) => p.team === team && p.group === code);
    let open = 0;
    for (const p of group) {
      if (!p.starter) continue;
      const k = playerSlice(p);
      if (k === "unknown") {
        m.unknown += p.cap;
        continue;
      }
      m.total += p.cap;
      if (k === "active") m.active += p.cap;
      else if (k === "questionable") m.questionable += p.cap;
      else {
        open += 1;
        if (k === "year") m.year += p.cap;
        else {
          m.out += p.cap;
          if (p.roster_status === "RES" || p.roster_status === "PUP" || p.roster_status === "NFI") m.reserve += p.cap;
        }
      }
    }
    // Fill each open place with the best-paid player on the field who is not a starter.
    const bench = group
      .filter((p) => !p.starter && (p.flag === "active" || p.flag === "questionable"))
      .sort((a, b) => b.cap - a.cap)
      .slice(0, open);
    for (const p of bench) {
      m.total += p.cap;
      if (p.flag === "active") m.active += p.cap;
      else m.questionable += p.cap;
    }
  }
  m.field = m.active + m.questionable;
  return m;
}

const groupsCache = new WeakMap<Snapshot, Map<number, Map<string, HistoryGroup>>>();

/** Earlier weeks' group money, by week, then by "team:group". */
function weekGroups(s: Snapshot): Map<number, Map<string, HistoryGroup>> {
  let byWeek = groupsCache.get(s);
  if (byWeek) return byWeek;
  byWeek = new Map();
  for (const r of s.history_groups) {
    let rows = byWeek.get(r.week);
    if (!rows) byWeek.set(r.week, (rows = new Map()));
    rows.set(`${r.team}:${r.group}`, r);
  }
  groupsCache.set(s, byWeek);
  return byWeek;
}

/**
 * The week a game's money comes from: its own week once that week is past and the
 * snapshot keeps it, so a week-9 game is judged on week-9 starters and statuses.
 * The current week and any week ahead use the current rosters.
 */
export function moneyWeek(s: Snapshot, week?: number): number {
  if (week === undefined || week >= s.week) return s.week;
  return weekGroups(s).has(week) ? week : s.week;
}

/**
 * An earlier week's money for a group set. Only the measures the comparison reads are
 * kept for an earlier week (`field` and `total`); the status breakdown is the current
 * week's alone.
 */
function pastMoney(s: Snapshot, week: number, team: string, codes: string[], mode: MatchupMode): GroupMoney {
  const m: GroupMoney = { total: 0, active: 0, questionable: 0, out: 0, reserve: 0, year: 0, unknown: 0, field: 0 };
  const rows = weekGroups(s).get(week);
  for (const code of codes) {
    const r = rows?.get(`${team}:${code}`);
    if (!r) continue;
    m.field += mode === "starters" ? r.starters : r.field;
    m.total += r.total;
  }
  m.active = m.field;
  return m;
}

/** A side's money in the given mode, for a game's week (the current week when left out). */
export function sideMoney(s: Snapshot, team: string, codes: string[], mode: MatchupMode, week?: number): GroupMoney {
  const w = moneyWeek(s, week);
  if (w !== s.week) return pastMoney(s, w, team, codes, mode);
  return mode === "starters" ? starterMoney(s, team, codes) : groupMoney(s, team, codes);
}

export function valueOf(m: GroupMoney, mode: MatchupMode): number {
  return mode === "full" ? m.total : m.field;
}

const rankCache = new WeakMap<Snapshot, Map<string, Record<string, number>>>();

/** Rank (1 = most) of each team's money in a group set, across the league. */
export function leagueRanks(s: Snapshot, codes: string[], mode: MatchupMode, week?: number): Record<string, number> {
  const w = moneyWeek(s, week);
  const key = `${w}:${mode}:${codes.join("+")}`;
  let cache = rankCache.get(s);
  if (!cache) rankCache.set(s, (cache = new Map()));
  const hit = cache.get(key);
  if (hit) return hit;
  const vals = s.teams.map((t) => ({ team: t.team, v: valueOf(sideMoney(s, t.team, codes, mode, w), mode) }));
  vals.sort((a, b) => b.v - a.v);
  const out = Object.fromEntries(vals.map((x, i) => [x.team, i + 1]));
  cache.set(key, out);
  return out;
}

const avgCache = new WeakMap<Snapshot, Map<string, number>>();

/**
 * The league average for a group set in a mode. Each side of a matchup is read against
 * its own group's average, so a cheap position (running backs) and a dear one
 * (linebackers) meet on the same footing: 1.4x average vs 0.7x average.
 */
export function leagueAverage(s: Snapshot, codes: string[], mode: MatchupMode, week?: number): number {
  const w = moneyWeek(s, week);
  const key = `${w}:${mode}:${codes.join("+")}`;
  let cache = avgCache.get(s);
  if (!cache) avgCache.set(s, (cache = new Map()));
  const hit = cache.get(key);
  if (hit !== undefined) return hit;
  const vals = s.teams.map((t) => valueOf(sideMoney(s, t.team, codes, mode, w), mode));
  const avg = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0;
  cache.set(key, avg);
  return avg;
}

/** Money as a multiple of the league average for its group set (1 = average). */
export function indexOf(value: number, avg: number): number {
  return avg > 0 ? value / avg : 0;
}

export interface Edge {
  pair: Pair;
  offTeam: string;
  defTeam: string;
  off: GroupMoney;
  def: GroupMoney;
  /** Each side against its own group's league average (1 = average). */
  offIndex: number;
  defIndex: number;
  /** The larger index over the smaller, at least 1. */
  ratio: number;
  /** League rank (1 = most money) of each side's group set, same measure. */
  offRank: number;
  defRank: number;
  /** The side ranked higher in the league for its own group set. */
  favors: "off" | "def";
}

/**
 * Both halves of a game: away offense vs home defense, then home offense vs away
 * defense. Pass the game's week to judge an earlier game on that week's money.
 */
export function gameEdges(s: Snapshot, away: string, home: string, mode: MatchupMode = "starters", week?: number): Edge[] {
  const out: Edge[] = [];
  for (const [offTeam, defTeam] of [
    [away, home],
    [home, away],
  ]) {
    for (const pair of PAIRS) {
      const off = sideMoney(s, offTeam, pair.off, mode, week);
      const def = sideMoney(s, defTeam, pair.def, mode, week);
      const offIndex = indexOf(valueOf(off, mode), leagueAverage(s, pair.off, mode, week));
      const defIndex = indexOf(valueOf(def, mode), leagueAverage(s, pair.def, mode, week));
      const hi = Math.max(offIndex, defIndex);
      const lo = Math.max(Math.min(offIndex, defIndex), 0.01);
      const offRank = leagueRanks(s, pair.off, mode, week)[offTeam];
      const defRank = leagueRanks(s, pair.def, mode, week)[defTeam];
      out.push({
        pair,
        offTeam,
        defTeam,
        off,
        def,
        offIndex,
        defIndex,
        ratio: hi / lo,
        offRank,
        defRank,
        favors: offRank <= defRank ? "off" : "def",
      });
    }
  }
  return out;
}

/**
 * The most lopsided rows, for the edge summary, measured by the gap in league rank
 * between the two sides. Ranks put a one-group set (running backs) and a two-group
 * set (interior line plus edge) on the same footing, which raw dollar ratios do not.
 * The quarterback row compares one player with three groups, so it is left out.
 */
export function biggestEdges(edges: Edge[], n = 2): Edge[] {
  const gap = (e: Edge) => Math.abs(e.offRank - e.defRank);
  return edges
    .filter((e) => e.pair.key !== "passgame")
    .sort((a, b) => gap(b) - gap(a) || b.ratio - a.ratio)
    .slice(0, n);
}

/** The winning and losing side of an edge. */
export function edgeSides(e: Edge) {
  return e.favors === "off"
    ? {
        win: e.offTeam,
        winLabel: e.pair.offLabel,
        winShort: e.pair.offShort,
        winRank: e.offRank,
        winMoney: e.off,
        winIndex: e.offIndex,
        lose: e.defTeam,
        loseLabel: e.pair.defLabel,
        loseShort: e.pair.defShort,
        loseRank: e.defRank,
        loseMoney: e.def,
        loseIndex: e.defIndex,
      }
    : {
        win: e.defTeam,
        winLabel: e.pair.defLabel,
        winShort: e.pair.defShort,
        winRank: e.defRank,
        winMoney: e.def,
        winIndex: e.defIndex,
        lose: e.offTeam,
        loseLabel: e.pair.offLabel,
        loseShort: e.pair.offShort,
        loseRank: e.offRank,
        loseMoney: e.off,
        loseIndex: e.offIndex,
      };
}

/** "Patriots front 6th vs Packers OL 28th", for a card. */
export function edgeShort(e: Edge, nick: (team: string) => string): string {
  const x = edgeSides(e);
  return `${nick(x.win)} ${x.winShort} ${ordinal(x.winRank)} vs ${nick(x.lose)} ${x.loseShort} ${ordinal(x.loseRank)}`;
}

/** "Patriots defensive front (6th) vs Packers offensive line (28th)" */
export function edgeText(e: Edge, nick: (team: string) => string): string {
  const x = edgeSides(e);
  return `${nick(x.win)} ${x.winLabel} (${ordinal(x.winRank)}) vs ${nick(x.lose)} ${x.loseLabel} (${ordinal(x.loseRank)})`;
}

/** "1.4×", for a group's money against its league average. */
export function indexLabel(index: number): string {
  return `${index.toFixed(1)}×`;
}
