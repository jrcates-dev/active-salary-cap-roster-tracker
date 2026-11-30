"use client";

import type { CSSProperties } from "react";
import { useViewState } from "@/lib/viewState";
import { money, ordinal } from "@/lib/format";
import { reserveLine } from "@/lib/availability";
import { statusHrefs, type RosterStatus } from "@/lib/rosterLink";
import { indexLabel, isMatchupMode, type GroupMoney, type MatchupMode } from "@/lib/matchup";
import { SEGMENT_LINK, sliceClass, Swatch, type SliceKey } from "../Availability";
import { ChartLink } from "../ChartLink";
import { Logo } from "../Logo";
import { Tip, TipHint, TipRow, TipTitle } from "../Tip";
import { Segmented } from "../ui/controls";

export interface MatchupRow {
  key: string;
  label: string;
  offLabel: string;
  defLabel: string;
  /** Position-group codes on each side, for links to those players. */
  offGroups: string[];
  defGroups: string[];
  /** Each side's money, league rank and multiple of the league average, per mode. */
  modes: Record<MatchupMode, { off: SideFigures; def: SideFigures }>;
}

export interface SideFigures {
  money: GroupMoney;
  rank: number;
  /** Money against the league average for its group set (1 = average). */
  index: number;
}

export interface MatchupSide {
  abbr: string;
  nick: string;
  logo: string | null;
  vars: CSSProperties;
}

export interface MatchupHalf {
  title: string;
  offTeam: MatchupSide;
  defTeam: MatchupSide;
  rows: MatchupRow[];
}

const SLICES: { k: SliceKey; f: keyof GroupMoney; label: string }[] = [
  { k: "active", f: "active", label: "Active" },
  { k: "questionable", f: "questionable", label: "Questionable" },
  { k: "inactive", f: "out", label: "Out" },
  { k: "year", f: "year", label: "Out for season" },
];

/**
 * Mirrored bars: the offense's group runs left from the spine, the defense it faces
 * runs right, one shared scale for the whole game. Each side is also read against its
 * own group's league average, so a cheap position and a dear one meet on the same
 * footing; the badge between them is the larger of those multiples over the smaller,
 * points at that side, and turns accent at 1.5x. Every
 * segment wears its own team's color, and the status reads from its pattern
 * (solid active, dotted questionable, striped out, hollow out for season), so money out stays
 * visible and a reader sees what an injury took away. Each segment links to the team's roster filtered to the
 * groups and that status.
 */
export function MatchupChart({ halves }: { halves: MatchupHalf[] }) {
  const [mode, setMode] = useViewState<MatchupMode>("matchup-mode", "starters", isMatchupMode);
  const scale = Math.max(1, ...halves.flatMap((h) => h.rows.flatMap((r) => [r.modes.full.off.money.total, r.modes.full.def.money.total])));
  const v = (m: GroupMoney) => (mode === "full" ? m.total : m.field);
  return (
    <div className="space-y-10">
      <div className="flex flex-wrap items-center justify-between gap-3 border-t-2 border-ink pt-2.5">
        <h2 className="display text-[24px] leading-none">Position matchups</h2>
        <Segmented<MatchupMode>
          label="Compare"
          value={mode}
          onChange={setMode}
          options={[
            { value: "starters", label: "Starters", title: "The depth chart's starters, active plus questionable" },
            { value: "field", label: "On the field", title: "Active plus questionable money, backups included" },
            { value: "full", label: "Full investment", title: "Every dollar in the group, healthy or not, practice squad aside" },
          ]}
        />
      </div>
      {halves.map((h) => (
        <section key={h.title} aria-label={h.title}>
          <div className="mb-4 grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 border-b border-line pb-2.5">
            {/* Logo, name and color key stay on one line; on a phone the name takes two lines, team over unit. */}
            <p className="tc display flex items-center justify-end gap-x-1.5 text-right text-[20px] leading-none sm:gap-x-2 sm:text-[22px]" style={h.offTeam.vars}>
              <span className="hidden sm:block">
                <Logo src={h.offTeam.logo} size={24} />
              </span>
              <span className="sm:hidden">
                <Logo src={h.offTeam.logo} size={20} />
              </span>
              <span className="flex min-w-0 flex-col items-end gap-y-0.5 sm:block">
                <span>{h.offTeam.nick}</span> <span className="text-ink-3">offense</span>
              </span>
              <span aria-hidden className="h-4 w-1.5 shrink-0 rounded-[2px]" style={{ background: "var(--team)" }} />
            </p>
            <span className="display w-[3.25rem] text-center text-sm text-ink-3">vs</span>
            <p className="tc display flex items-center gap-x-1.5 text-[20px] leading-none sm:gap-x-2 sm:text-[22px]" style={h.defTeam.vars}>
              <span aria-hidden className="h-4 w-1.5 shrink-0 rounded-[2px]" style={{ background: "var(--team)" }} />
              <span className="flex min-w-0 flex-col items-start gap-y-0.5 sm:block">
                <span>{h.defTeam.nick}</span> <span className="text-ink-3">defense</span>
              </span>
              <span className="hidden sm:block">
                <Logo src={h.defTeam.logo} size={24} />
              </span>
              <span className="sm:hidden">
                <Logo src={h.defTeam.logo} size={20} />
              </span>
            </p>
          </div>
          <div className="space-y-5">
            {h.rows.map((r) => {
              const { off, def } = r.modes[mode];
              const a = v(off.money);
              const b = v(def.money);
              const hi = Math.max(off.index, def.index);
              const lo = Math.max(Math.min(off.index, def.index), 0.01);
              const ratio = hi / lo;
              const offWins = off.index >= def.index;
              const strong = ratio >= 1.5;
              const even = ratio < 1.05;
              const badge = even ? "Even" : `${ratio.toFixed(1)}×`;
              const against = `${cap(r.offLabel)} ${indexLabel(off.index)} the league average, ${r.defLabel} ${indexLabel(def.index)}`;
              return (
                <div key={r.key}>
                  <p className="eyebrow mb-1.5 text-center">{r.label}</p>
                  <div className="grid grid-cols-[minmax(0,1fr)_3.25rem_minmax(0,1fr)] items-center gap-2">
                    <Bar
                      money={off.money}
                      vars={h.offTeam.vars}
                      scale={scale}
                      dir="left"
                      title={`${h.offTeam.nick} ${r.offLabel}`}
                      hrefs={statusHrefs(h.offTeam.abbr, { groups: r.offGroups })}
                    />
                    <span
                      className={`num flex h-6 items-center justify-center gap-0.5 rounded-sm text-xs font-semibold ${
                        strong ? "bg-accent text-accent-ink" : even ? "bg-surface-2 text-ink-3" : "bg-surface-2 text-ink"
                      }`}
                      title={
                        even
                          ? `Even against the league average. ${against}.`
                          : `${offWins ? h.offTeam.nick : h.defTeam.nick} ${badge} stronger against the league average. ${against}.`
                      }
                    >
                      {!even && offWins && <Caret dir="left" />}
                      {badge}
                      {!even && !offWins && <Caret dir="right" />}
                    </span>
                    <Bar
                      money={def.money}
                      vars={h.defTeam.vars}
                      scale={scale}
                      dir="right"
                      title={`${h.defTeam.nick} ${r.defLabel}`}
                      hrefs={statusHrefs(h.defTeam.abbr, { groups: r.defGroups })}
                    />
                  </div>
                  <div className="mt-1.5 grid grid-cols-[minmax(0,1fr)_3.25rem_minmax(0,1fr)] gap-2 text-xs text-ink-3">
                    <p className="num truncate text-right">
                      <span className="hidden sm:inline">{cap(r.offLabel)} · </span>
                      <span className="font-medium text-ink">{money(a)}</span> · {indexLabel(off.index)} avg · {ordinal(off.rank)}
                    </p>
                    <span />
                    <p className="num truncate">
                      {ordinal(def.rank)} · {indexLabel(def.index)} avg · <span className="font-medium text-ink">{money(b)}</span>
                      <span className="hidden sm:inline"> · {cap(r.defLabel)}</span>
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

function Caret({ dir }: { dir: "left" | "right" }) {
  return (
    <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden>
      <path d={dir === "left" ? "M6 1 2 4l4 3z" : "M2 1l4 3-4 3z"} fill="currentColor" />
    </svg>
  );
}

function Bar({
  money: m,
  vars,
  scale,
  dir,
  title,
  hrefs,
}: {
  money: GroupMoney;
  vars: CSSProperties;
  scale: number;
  dir: "left" | "right";
  title: string;
  hrefs: Record<RosterStatus, string>;
}) {
  const total = SLICES.reduce((acc, s) => acc + (m[s.f] as number), 0);
  return (
    <Tip
      className={`tc flex h-5 w-full ${dir === "left" ? "justify-end" : "justify-start"}`}
      style={vars}
      content={
        <div>
          <TipTitle>{title}</TipTitle>
          {SLICES.map((s) =>
            (m[s.f] as number) > 0 ? (
              <div key={s.k}>
                <TipRow label={s.label} value={money(m[s.f] as number)} swatch={<Swatch k={s.k} team={vars} />} />
                {s.k === "inactive" && reserveLine(m.out, m.reserve) && <p className="mb-0.5 text-ink-3">{reserveLine(m.out, m.reserve)}</p>}
              </div>
            ) : null,
          )}
          {total > 0 && <TipHint />}
        </div>
      }
    >
      <div
        className={`flex h-full gap-[2px] ${dir === "left" ? "bar-grow-r flex-row-reverse" : "bar-grow"}`}
        style={{ width: `${(total / scale) * 100}%` }}
      >
        {SLICES.map((s) => {
          const val = m[s.f] as number;
          if (val <= 0) return null;
          return (
            <div key={s.k} className={`${sliceClass(s.k, "team")} relative h-full min-w-[2px] rounded-[3px]`} style={{ flexGrow: val, flexBasis: 0 }}>
              <ChartLink
                href={hrefs[s.k as RosterStatus]}
                label={`${title}, ${s.label} ${money(val)}: show these players`}
                className={SEGMENT_LINK}
              />
            </div>
          );
        })}
      </div>
    </Tip>
  );
}

const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
