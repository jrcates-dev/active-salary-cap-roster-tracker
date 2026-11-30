"use client";

import { useMemo, useState, type CSSProperties } from "react";
import { outOf, reserveLine } from "@/lib/availability";
import { money } from "@/lib/format";
import { deadHref, weekStatusHrefs } from "@/lib/rosterLink";
import type { HistoryRow } from "@/lib/types";
import { AvailabilityBar, SLICE_SHORT, slicesOf, Swatch, type SliceKey } from "../Availability";
import { useViewState } from "@/lib/viewState";
import { byDir, SortChip, useFocusSort } from "../Sort";
import { TeamChip } from "../TeamChip";
import { Tip, TipRow, TipTitle } from "../Tip";
import { SectionHead } from "../ui";
import { Select, StepButton } from "../ui/controls";

/** The legend entries, each of which ranks the board by its money when clicked. */
const SORT_KEYS: SliceKey[] = ["active", "questionable", "inactive", "year", "unknown", "dead"];

const COLUMN: Partial<Record<SliceKey, (r: HistoryRow) => number>> = {
  active: (r) => r.cap_active,
  questionable: (r) => r.cap_questionable,
  inactive: outOf,
  year: (r) => r.cap_inactive_year ?? 0,
  unknown: (r) => r.cap_unknown,
};

/** A word or two naming the ranked money under each team's number. */
const SHORT: Record<string, string> = {
  active: "active",
  inactive: "out",
  questionable: "questionable",
  year: "for season",
  unknown: "practice squad",
  dead: "dead money",
};

/**
 * Money on players who are not playing this week: this game's absences and every
 * reserve list, the ones done for the season too. Dead money is drawn on the bar and
 * has its own chip, but it is a front-office figure, not this week's injuries, so it
 * stays out of the default ranking.
 */
const playersOut = (r: HistoryRow) => outOf(r) + (r.cap_inactive_year ?? 0);

/** What the number beside each bar means, by the legend entry that ranks the board. */
const MEANING: Record<string, string> = {
  active: "Cap money on players active for this week's game.",
  questionable: "Cap money on players listed questionable for this week's game.",
  inactive:
    "Cap money out for this week's game but not for good: ruled out (or out last game, with no status yet), doubtful, an injured gameday inactive, or on a reserve list (IR, PUP, NFI, suspension) with a way back this season.",
  year: "Cap money on a reserve list that is done for the season.",
  unknown: "Cap money on the practice squad and anyone without a game status.",
  dead: "Dead money: this year's cap charges for players no longer on the team. The same figure every week.",
};

export interface BoardTeam {
  team: string;
  nick: string;
  name: string;
  logo: string | null;
  vars: CSSProperties;
  /** Dead money for the year, 0 when the hand-entered team totals lack it. */
  dead: number;
}

/**
 * All 32 teams on one shared axis, ranked by money on players out (this week's
 * absences and every reserve list) until the reader picks a legend entry. Dead money
 * is a season figure, so every week shows the current one. Clicking an entry ranks teams by that money;
 * a second click flips the order and a third clears the focus, back to this
 * default view. While an entry is picked, its band is outlined and the rest fade.
 * A week picker replays past weeks and keeps the chosen order. Each segment links
 * to that team's roster filtered to those players: the live roster in the current
 * week, and that week's list of who was out in an earlier one.
 */
export function InactiveBoard({
  title,
  teams,
  history,
  week,
}: {
  title: string;
  teams: BoardTeam[];
  history: HistoryRow[];
  week: number;
}) {
  const weeks = useMemo(() => [...new Set(history.map((h) => h.week))].sort((a, b) => a - b), [history]);
  const [shown, setShown] = useViewState("money-out-week", week, (v) => weeks.includes(v as number));
  const [sort, toggleSort] = useFocusSort<SliceKey>("money-out", "inactive");
  // Bars grow once on first paint; a re-sort moves rows, which must not replay it.
  const [animate, setAnimate] = useState(true);
  const byTeam = Object.fromEntries(teams.map((t) => [t.team, t]));
  const deadOf = (r: HistoryRow) => byTeam[r.team]?.dead ?? 0;
  const amount = (r: HistoryRow, k: SliceKey) => (k === "dead" ? deadOf(r) : (COLUMN[k]?.(r) ?? 0));
  // Unfocused, the board ranks and labels each team by the money on players out.
  const value = (r: HistoryRow) => (sort.focused ? amount(r, sort.key) : playersOut(r));
  const rows = history
    .filter((h) => h.week === shown && h.unit === "all" && byTeam[h.team])
    .sort(
      (a, b) =>
        byDir(value(a), value(b), sort.dir) ||
        byDir(playersOut(a), playersOut(b), "desc") ||
        byTeam[a.team].nick.localeCompare(byTeam[b.team].nick),
    );
  const scale = Math.max(1, ...rows.map((r) => r.cap_total + deadOf(r)));
  const idx = weeks.indexOf(shown);
  const pickWeek = (w: number) => {
    setAnimate(false);
    setShown(w);
  };

  return (
    <div>
      <SectionHead
        title={title}
        aside={
          weeks.length > 1 && (
            <div className="flex items-center gap-1" role="group" aria-label="Week">
              <StepButton dir="prev" label="Previous week" disabled={idx <= 0} onClick={() => pickWeek(weeks[idx - 1])} />
              <Select label="Show week" value={shown} onChange={(v) => pickWeek(Number(v))}>
                {weeks.map((w) => (
                  <option key={w} value={w}>
                    Week {w}
                    {w === week ? " · now" : ""}
                  </option>
                ))}
              </Select>
              <StepButton dir="next" label="Next week" disabled={idx >= weeks.length - 1} onClick={() => pickWeek(weeks[idx + 1])} />
            </div>
          )
        }
      />
      <div className="mb-3 -ml-2 flex flex-wrap items-center gap-0.5" role="group" aria-label="Rank teams by">
        {SORT_KEYS.map((k) => (
          <SortChip
            key={k}
            active={sort.focused && sort.key === k}
            dir={sort.dir}
            onClick={() => {
              setAnimate(false);
              toggleSort(k);
            }}
            label={SLICE_SHORT[k]}
            swatch={<Swatch k={k} />}
            ascLabel="least money first"
            descLabel="most money first"
          />
        ))}
      </div>
      <ol className="space-y-1">
        {rows.map((r, i) => {
          const t = byTeam[r.team];
          return (
            <li
              key={r.team}
              className="tc grid grid-cols-[1.25rem_3.75rem_minmax(0,1fr)_5.75rem] items-center gap-x-3 sm:grid-cols-[1.5rem_7.5rem_minmax(0,1fr)_8.5rem]"
              style={t.vars}
            >
              <span className="num text-right text-xs text-ink-3">{i + 1}</span>
              <TeamChip team={t.team} nick={t.nick} logo={t.logo} vars={t.vars} size="sm" abbrOnPhone />
              <AvailabilityBar
                scale={scale}
                height={10}
                title={`${t.name} · Week ${shown}`}
                slices={{ ...slicesOf(r), dead: deadOf(r) }}
                emphasis={sort.focused ? sort.key : undefined}
                animate={animate}
                subject={t.name}
                hrefs={{ ...weekStatusHrefs(t.team, shown, week), dead: deadHref(t.team) }}
              />
              <Tip
                as="span"
                className="num cursor-help text-right leading-tight whitespace-nowrap"
                content={<ValueTip team={t.name} week={shown} row={r} dead={t.dead} sortKey={sort.focused ? sort.key : null} />}
              >
                <span className="block text-sm font-medium">{money(value(r))}</span>
                <span className="block text-[11px] text-ink-3">{sort.focused ? SHORT[sort.key] : "players out"}</span>
              </Tip>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/**
 * The tooltip on the number beside a bar: what the number counts and, for the
 * default total, the kinds of money out it adds up.
 */
function ValueTip({
  team,
  week,
  row,
  dead,
  sortKey,
}: {
  team: string;
  week: number;
  row: HistoryRow;
  dead: number;
  sortKey: SliceKey | null;
}) {
  if (sortKey) {
    return (
      <>
        <TipTitle>
          {team} · Week {week}
        </TipTitle>
        <p className="text-ink-2">{MEANING[sortKey]}</p>
      </>
    );
  }
  return (
    <>
      <TipTitle>
        {team} · Week {week}
      </TipTitle>
      <p className="mb-1.5 text-ink-2">
        Players out: cap money on players not on the field this week, out for this game or done for the season. Dead money is shown
        beside it and ranks the board from its own chip.
      </p>
      <TipRow label="Out" value={money(outOf(row))} swatch={<Swatch k="inactive" />} />
      {reserveLine(outOf(row), row.cap_inactive_season) && (
        <p className="mb-0.5 text-ink-3">{reserveLine(outOf(row), row.cap_inactive_season)}</p>
      )}
      <TipRow label="Out for season" value={money(row.cap_inactive_year ?? 0)} swatch={<Swatch k="year" />} />
      <div className="mt-1 border-t border-line pt-1">
        <TipRow label="Players out" value={money(playersOut(row))} />
      </div>
      <TipRow label="Dead money" value={money(dead)} swatch={<Swatch k="dead" />} />
    </>
  );
}
