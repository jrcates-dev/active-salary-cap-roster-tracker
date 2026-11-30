import type { Metadata } from "next";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { Hero, WRAP } from "@/components/ui";
import { teamVars } from "@/design/tokens";
import { getSnapshot } from "@/lib/data";
import { money, pct, stampLabel } from "@/lib/format";

export const metadata: Metadata = { title: "Methodology" };

export default async function MethodologyPage() {
  const s = await getSnapshot();
  const rec = s.reconcile;
  const teamName = Object.fromEntries(s.teams.map((t) => [t.team, t.name]));
  const teamOf = Object.fromEntries(s.teams.map((t) => [t.team, t]));
  const estimated = s.summary.reduce((a, t) => a + t.players_estimated, 0);
  const derived = s.summary.reduce((a, t) => a + (t.players_rookie_derived ?? 0), 0);

  return (
    <>
    <Hero eyebrow={`${s.season} season · Week ${s.week} · built ${stampLabel(s.generated_at)}`} title="Methodology" />
    <main className={`${WRAP} py-8 sm:py-10`}>
      <div className="max-w-2xl space-y-12">

        <Section title="Sources">
          <li>
            Contracts, players, weekly rosters, injury reports, depth charts and schedules: <A href="https://github.com/nflverse">nflverse</A> (CC BY
            4.0).
            Contract data in nflverse comes from <A href="https://overthecap.com">OverTheCap</A>.
          </li>
          <li>
            Dead money (each team&apos;s total and its charges of $100K and up), cap space, reconciliation targets, and the cap number of anyone the
            contracts file has not caught up with (a new signing, a restructure): read once a day from <A href="https://overthecap.com">OverTheCap</A>&apos;s
            public team cap pages and its league cap space page
            {s.freshness?.reference_as_of && s.freshness.reference_as_of !== "fixture" ? ` (last read ${s.freshness.reference_as_of})` : ""}. Those figures
            change when OverTheCap posts a move, so a signing or release shows here a day or so after it is on OverTheCap.
          </li>
          <li>Team colors and logos: the nflverse team table.</li>
        </Section>

        <Section title="What counts">
          <li>Every player on the latest roster, at his {s.season} cap number: the 53, gameday inactives, injured reserve, PUP, NFI, suspended and the exempt list.</li>
          <li>
            Practice squad players at their practice squad pay: OverTheCap&apos;s figure where the contracts file has one (veterans are paid more than the
            minimum, and game-day elevations add to it), otherwise the {money(247_500)} minimum, prorated from the week they joined the squad.
          </li>
          <li>
            Salaries are paid in 18 weekly checks, so a player who joined after week 1 counts only the weeks left (a week-8 signing counts 11/18 of his
            salary).
          </li>
          <li>Released, retired and traded players leave their old team&apos;s total.</li>
          <li>Dead money sits beside the roster total and never inside a position group.</li>
          <li>Teams on a bye keep their statuses from the last week they played.</li>
          <li>
            The week shown is the earliest with a game still to play. Until the league posts a week&apos;s roster, the latest roster carries forward with
            last week&apos;s inactives back on the active list.
          </li>
        </Section>

        <Section title="Availability">
          <li>
            <B>Out</B>: money missing from this game but not for good. That is anyone ruled out or doubtful before the game, on the official inactive
            list once it is played (if he was on that week&apos;s injury report), or on injured reserve, PUP, NFI, suspension or another reserve list with a way back this season.
          </li>
          <li>
            A healthy scratch, inactive on gameday without being on the injury report, counts as active.
          </li>
          <li>
            <B>Gameday inactives</B>: teams post their inactives 90 minutes before kickoff, and the official list only reaches the free data after
            the game. On game days the site reads each team&apos;s list from ESPN&apos;s game rosters every 10 minutes and marks it unofficial: a
            player on the injury report who is on the list is out for the game (&ldquo;Inactive today&rdquo;), and a questionable or doubtful player
            who is dressing counts as active. Players ruled out, on a reserve list or on the practice squad stay as they are, and a healthy scratch
            still counts as active. ESPN keeps last game&apos;s inactives on a team&apos;s list until kickoff, so a player who was inactive last game
            and is on the list again stays as the injury report has him. Each matchup says whether its lists are in. The official list replaces
            ESPN&apos;s the morning after the game.
          </li>
          <li>
            A player who missed his team&apos;s last game hurt (ruled out, or listed doubtful or questionable and then inactive) stays out between games, tagged &ldquo;Out last game&rdquo;, until the new week&apos;s
            report says otherwise: listed questionable moves him to Questionable, ruled out or doubtful keeps him out, and a game-status report
            without him on it means he was cleared and counts as active. A bye in between does not reset it.
          </li>
          <li>
            Each player who is out carries a tag that says which: &ldquo;Inactive this week&rdquo; (or ruled out, or doubtful) for this game only, or the
            reserve list with when he can come back, like &ldquo;IR, eligible week 12&rdquo;. IR, PUP and NFI hold a player out at least four games, so
            the eligible week is the fifth game after the first week he showed up on the list. The free data has no placement date, so that week is an
            estimate. A player designated to return, with his practice window open, says so. Tooltips on the out band split it the same way: how much
            is on a reserve list and how much is out for this game only.
          </li>
          <li>
            <B>Out for season</B>: reserve-list money that will not play again this year, drawn as a pinstriped band. No free feed says an injury ends
            a season, so two signals decide: a hand-kept table of reported season-ending injuries (torn ACL, patellar tendon, Achilles and the like),
            checked by date, and the roster codes, since a player whose 21-day return window closes without activation must stay on reserve all
            season. Everyone else on a reserve list counts as able to return. The table can lag the news by a few days, so a player shut down quietly
            stays in &ldquo;Out&rdquo; until it is updated.
          </li>
          <li>
            <B>Questionable</B>: listed questionable on the latest report for a game not yet played. Counts as on the field until ruled out or until his
            team&apos;s inactive list is in. Once a
            game is final, everyone not on the inactive list counts as active, and so does a healthy scratch.
          </li>
          <li>
            <B>Practice squad</B>: the practice squad and anyone the roster file has no gameday status for.
          </li>
        </Section>

        <Section title="Starters">
          <li>
            <B>The star</B> next to a name marks a starter: the first name in a slot on the team&apos;s depth chart (ESPN&apos;s, via nflverse,
            refreshed daily). That is the 11 on offense in a three-receiver set, the base defense plus the nickel back, and the kicker, punter and long
            snapper. A fullback, holder and the return men are not counted as starters.
          </li>
          <li>
            A player who is out keeps the role he had before he went out: the chart from his last available game, or from before the opener if he has
            been out all season. Teams move injured players down the chart, which would otherwise hide the absences that cost the most.
          </li>
        </Section>

        <Section title="Matchups">
          <li>
            Each offensive group faces the defense it plays against: offensive line against interior line and edge, receivers and tight ends against the
            secondary, running backs against linebackers, quarterback against pass rush and secondary.
          </li>
          <li>
            Bars compare the depth chart&apos;s starters who are on the field by default (the 11 on offense, the base defense plus the nickel back). When a
            starter is out, the next man up takes his place: the group&apos;s best-paid player on the field who is not a starter. The other views are everyone on the field (active plus questionable)
            and full investment. Practice squad money is left out of every matchup bar.
          </li>
          <li>
            Each side also shows its money as a multiple of the league average for the same group and view, so 1.4× avg means 40% more than a typical
            team spends there. The badge on a row is the ratio of the two multiples.
          </li>
          <li>
            The two biggest edges are the rows with the widest gap in league rank, leaving out the quarterback row. Money measures investment and
            availability, not form.
          </li>
          <li>
            An earlier game&apos;s edges come from that week&apos;s starters and statuses, rebuilt from the nflverse weekly rosters and injury reports.
            The bars and lists on its page still show the current week.
          </li>
          <li>
            Once a game is played, each row gets one measure for the offense from nflverse&apos;s weekly team stats: sacks per dropback for the line of
            scrimmage, yards per target for pass catchers against coverage, yards per carry (every run, the quarterback&apos;s too) for the backfield
            against linebackers, and EPA per dropback for the quarterback against the pass defense. The offense wins the row when it beats the
            league&apos;s rate for the season; otherwise the defense does. An edge held up when the side with more money won its row.
          </li>
          <li>
            The scorecard on the Matchups page counts every played row this season, and singles out the big edges: the sides 10 or more places apart
            in league rank.
          </li>
          <li>
            The site is rebuilt on a schedule, so between builds a page reads your clock: a game past kickoff with no final score shows as in progress,
            and an inactive deadline that has passed says the lists are late. An open page checks every few minutes for a newer build and offers a
            refresh.
          </li>
        </Section>

        <Section title="Ages">
          <li>
            Ages come from the birth dates in the nflverse players file and are worked out for the day the data was pulled, so they move forward with
            each daily build. A player&apos;s age is to the tenth of a year and rounded down, the way ages are: he reads 30.0 from his 30th birthday
            until about five weeks after it.
          </li>
          <li>
            <B>Team ages</B> average everyone on the roster or a reserve list, leaving out the practice squad and the kickers, punters and long
            snappers, whose long careers would pull a team older. Each player counts at his exact age; the average is rounded to a tenth.
          </li>
        </Section>

        <Section title="Week by week">
          <li>
            Past weeks are rebuilt daily from the nflverse roster and injury files, which keep each week, with today&apos;s contracts.
          </li>
          <li>
            <B>Players who left.</B> Once a player is released or traded, OverTheCap drops his deal&apos;s seasons from this year on, so the free
            contracts file no longer prices him. He stays on his old team&apos;s books for the weeks he was there, at the cap number each run
            remembered while his deal was active (every day&apos;s run keeps what OverTheCap&apos;s team page showed for him); failing that, at the figure on
            his team&apos;s OverTheCap page as the <A href="https://web.archive.org">Internet Archive</A> saved it while he was there, or one typed in by hand; a one-year or new deal at the
            same derivation as any new deal; and a traded player at his new team&apos;s share of his salary spread back over a full season (a floor: his
            old bonus proration is not in the file).
          </li>
        </Section>

        <Section title="Per year and contract">
          <li>
            A cap number can sit far from what a player is paid: a signing bonus is charged a slice at a time, often into void years added only to spread
            it. <B>Per year</B> in the roster table is his average cash a season from this one to the last season of the deal he is paid for.
          </li>
          <li>
            The <B>Contract</B> strip has one bar per season left, as tall as that season&apos;s cash: this season, then later seasons that are
            guaranteed (solid) or not (hollow, the team can still cut him). Its hover lists each season&apos;s cap and cash and the dead cap if he is
            released after this season: bonus proration still to come plus guaranteed salary still owed, before any offset.
          </li>
          <li>
            A placeholder season at the end of a deal (under a fifth of the average before it) is listed but left out of the average. A deal with no
            year-by-year breakdown in the free data, most new rookie deals, shows its average per year instead. Practice squad players show none.
          </li>
        </Section>

        <Section title="Contracts">
          <li>
            Any player name, and any tile in the treemap once it is zoomed into his group, opens his contract: the deal OverTheCap lists for him in the
            nflverse contracts file (type, value, years, per year, total guarantees) and, season by season, the base salary, each bonus, the cap number,
            the cash and the guaranteed salary. The link can be shared; it opens the page with the contract showing.
          </li>
          <li>
            <B>Dead money and cap savings</B> are worked out here. Cut before June 1: all bonus proration still to come and all guaranteed salary still
            owed land that season. Cut after June 1 (or designated as one): that season&apos;s proration and guarantee land now and the rest the next
            season. Traded: only the bonus proration stays behind. Option bonuses are spread over up to five seasons like a signing bonus. Offsets
            from a new team are not taken off.
          </li>
          <li>
            <B>Signing bonus</B> is worked out too, since the free data has the proration but not the bonus. For a player new to his team it is the
            first season&apos;s proration times the seasons it is spread over (five at most); for an extension it is the signing season&apos;s cash less
            the salary and other bonuses listed. It can read high when other money was paid that year, and is left blank when the numbers do not fit.
          </li>
          <li>
            Not in the free data: which guarantees are full and which cover injury only, when guarantees vest, incentives, offsets, and the
            season-by-season lines of most new rookie deals (those show the signed terms only).
          </li>
        </Section>

        <Section title="Estimates">
          <li>
            <B>Rookie scale</B> ({derived} players): {s.season} draft picks without a cap line. Rounds 1 to 3 take 8/11 of the contract&apos;s average per
            year; later rounds take the average less {money(210_000)}, never below the {money(885_000)} minimum. Undrafted rookies take{" "}
            {money(885_000)} plus a third of any bonus; a rookie claimed or traded takes {money(885_000)} for his new team. From the third round on, a
            rookie on injured reserve is paid the {money(515_000)} split salary for the weeks since he went on it. A veteran on a one-year minimum deal
            counts {money(1_075_000)} plus his bonus (the Veteran Salary Benefit). All of these are prorated from the week the player joined the team
            (for a player promoted from the practice squad, the week of the promotion).
          </li>
          <li>
            <B>League minimum</B> ({estimated} players): players with no contract at all, at the minimum for their experience, prorated from the week
            they joined.
          </li>
          <li>Estimated players carry an &ldquo;est&rdquo; tag in the roster table.</li>
          <li>
            <B>Dead money for recent releases</B>: a player released since the OverTheCap dead money table was last read gets an estimated charge
            until it is refreshed. A vested veteran (four or more seasons) who was on the Week 1 roster has the season&apos;s salary guaranteed, so
            his whole cap number stays; anyone else leaves his bonus proration plus the salary paid for the weeks he was on the books. These carry
            &ldquo;estimated&rdquo; in the team&apos;s dead money list.
          </li>
        </Section>

        {rec && (
          <Section title="Reconciliation">
            <li>
              Each team&apos;s counted total is checked against OverTheCap&apos;s published active cap as of {rec.reference_as_of}. A team passes within{" "}
              {pct(rec.tolerance, 0)}, or within its own disclosed allowance for a gap that is understood.{" "}
              <B>
                {rec.teams_checked - rec.teams_failing - (rec.teams_moved ?? 0)} of {rec.teams_checked} teams pass
                {rec.teams_moved ? `, and ${rec.teams_moved} have moved since then` : ""}.
              </B>{" "}
              OverTheCap&apos;s figures are read once a day, so they describe the rosters on that day. A trade, cut or new contract since then moves a
              team&apos;s total here and on OverTheCap alike; those teams are marked as moved, with the moves we can see, until the next read. The daily
              job also flags any team whose total moves more than 1% day over day.
            </li>
            {rec.teams
              .filter((t) => t.moved && t.moves?.length)
              .map((t) => (
                <li key={`moved-${t.team}`}>
                  <B>{teamName[t.team] ?? t.team}</B> ({t.diff_pct > 0 ? "+" : ""}
                  {pct(t.diff_pct)}) since {rec.reference_as_of}: {t.moves?.join(", ")}
                </li>
              ))}
            {rec.teams
              .filter((t) => t.allowance && !t.moved)
              .map((t) => (
                <li key={t.team}>
                  <B>{teamName[t.team] ?? t.team}</B> ({t.diff_pct > 0 ? "+" : ""}
                  {pct(t.diff_pct)}, allowed {pct(t.allowance ?? 0)}): {t.note}
                </li>
              ))}
            <li className="list-none">
              <div className="card mt-2 overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="tbl w-full min-w-[520px] text-sm">
                    <thead className="bg-surface-2">
                      <tr>
                        <th className="text-left">Team</th>
                        <th className="text-right">This site</th>
                        <th className="text-right">OverTheCap</th>
                        <th className="text-right">Difference</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...rec.teams]
                        .sort((a, b) => Math.abs(b.diff_pct) - Math.abs(a.diff_pct))
                        .map((t) => (
                          <tr key={t.team}>
                            <td>
                              <Link
                                href={`/team/${t.team}`}
                                className="tc inline-flex items-center gap-2 text-ink hover:underline"
                                style={teamOf[t.team] ? teamVars(teamOf[t.team]) : undefined}
                              >
                                <Logo src={teamOf[t.team]?.logo_url} size={18} />
                                {teamName[t.team] ?? t.team}
                              </Link>
                            </td>
                            <td className="num text-right">{money(t.nflverse_total)}</td>
                            <td className="num text-right">{money(t.otc_active)}</td>
                            <td className="num text-right">
                              <span className={t.ok && !t.moved ? "text-ink-2" : "font-semibold text-ink"}>
                                {t.diff_pct > 0 ? "+" : ""}
                                {pct(t.diff_pct)}
                              </span>
                              {!t.ok && <span className="ml-2 text-xs text-accent">outside gate</span>}
                              {t.moved && <span className="ml-2 text-xs text-ink-3">moved since</span>}
                              {t.ok && !t.moved && t.allowance ? <span className="ml-2 text-xs text-ink-3">known gap</span> : null}
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </li>
          </Section>
        )}
      </div>
    </main>
    </>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="display mb-3 border-t-2 border-ink pt-2.5 text-[24px] leading-none">{title}</h2>
      <ul className="list-disc space-y-2 pl-5 text-[15px] leading-relaxed text-ink-2 marker:text-ink-3">{children}</ul>
    </section>
  );
}

function B({ children }: { children: React.ReactNode }) {
  return <strong className="font-semibold text-ink">{children}</strong>;
}

function A({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a href={href} className="text-ink underline decoration-line-2 underline-offset-4 transition-colors duration-(--dur-1) hover:decoration-ink">
      {children}
    </a>
  );
}
