import { Note, SectionHead } from "@/components/ui";
import { BIG_GAP, scorecard, share, type ScoreRow } from "@/lib/results";
import type { Snapshot } from "@/lib/types";

/**
 * The season so far: when one side of a matchup row had much more starter money than
 * the other (BIG_GAP or more places apart in league rank), how often did it win the
 * row? Every row is the baseline, so a lift over it is what the money explains.
 */
export function Scorecard({ s }: { s: Snapshot }) {
  const card = scorecard(s);
  if (card.games === 0) return null;
  const big = card.rows.reduce((n, r) => n + r.big, 0);
  const bigHeld = card.rows.reduce((n, r) => n + r.bigHeld, 0);
  const all = card.rows.reduce((n, r) => n + r.all, 0);
  const allHeld = card.rows.reduce((n, r) => n + r.allHeld, 0);
  return (
    <section aria-labelledby="scorecard" className="mt-12">
      <SectionHead id="scorecard" title="Did the money edges hold up?" count={`${card.games} games through week ${card.throughWeek}`} />
      <p className="max-w-3xl text-[15px] text-ink-2">
        When one side of a matchup had {BIG_GAP}+ places more starter money in the league ranks, it won the row{" "}
        <span className="num font-semibold text-ink">
          {bigHeld} of {big} times ({share(bigHeld, big)})
        </span>
        . Across every row the side with more money won {share(allHeld, all)}.
      </p>
      <div className="mt-5 grid gap-x-6 gap-y-5 sm:grid-cols-2 lg:grid-cols-4 [&>*]:min-w-0">
        {card.rows.map((r) => (
          <Row key={r.key} r={r} league={card.league} />
        ))}
      </div>
      <Note>
        Each game is judged on its own week&apos;s starters and statuses. A row is won when the favored offense beats the league rate this season,
        or the favored defense holds the offense under it. Stats from nflverse; runs count every carry, the quarterback&apos;s too.
      </Note>
    </section>
  );
}

function Row({ r, league }: { r: ScoreRow; league: ScoreRow["offFavored"] }) {
  const m = r.measure;
  const fig = (c: ScoreRow["offFavored"]) => {
    const v = m.rate(c);
    return v === null ? "–" : m.short(v);
  };
  return (
    <div className="border-t border-line-2 pt-3">
      <p className="eyebrow mb-1">{r.label}</p>
      <p className="num">
        <span className="fig text-[30px] leading-none">{share(r.bigHeld, r.big)}</span>
        <span className="ml-2 text-[13px] text-ink-3">
          {r.bigHeld} of {r.big} big edges held
        </span>
      </p>
      <p className="mt-2 text-xs text-ink-3">{m.name} in the big edges</p>
      <dl className="num mt-1 space-y-0.5 text-[13px]">
        <div className="flex justify-between gap-3">
          <dt className="text-ink-3">Offense had the money ({r.offFavoredGames})</dt>
          <dd>{fig(r.offFavored)}</dd>
        </div>
        <div className="flex justify-between gap-3">
          <dt className="text-ink-3">Defense had the money ({r.defFavoredGames})</dt>
          <dd>{fig(r.defFavored)}</dd>
        </div>
        <div className="flex justify-between gap-3">
          <dt className="text-ink-3">League, every game</dt>
          <dd>{fig(league)}</dd>
        </div>
      </dl>
      <p className="mt-1 text-xs text-ink-3">Every row, big or not: {share(r.allHeld, r.all)} held</p>
    </div>
  );
}
