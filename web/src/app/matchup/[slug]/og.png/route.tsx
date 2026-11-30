import { displayColor } from "@/design/tokens";
import { getSnapshot, kickoffLabel, matchupHref } from "@/lib/data";
import { biggestEdges, edgeText, gameEdges } from "@/lib/matchup";
import { OG_INK_3, ogCard } from "@/lib/og";

// A 1200×630 PNG written at build time (the site is a static export), named .png so
// the static host serves it as an image.
export const dynamic = "force-static";
export const dynamicParams = false;

const slugOf = (g: Parameters<typeof matchupHref>[0]) => matchupHref(g).split("/").pop()!;

export async function generateStaticParams() {
  const s = await getSnapshot();
  const params = s.games.map((g) => ({ slug: slugOf(g) }));
  return params.length ? params : [{ slug: "none" }];
}

/** A game's share card: both teams in their colors, the score or kickoff, and the biggest money edge. */
export async function GET(_req: Request, { params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const s = await getSnapshot();
  const g = s.games.find((x) => slugOf(x) === slug);
  if (!g) {
    return ogCard({ eyebrow: `${s.season} season`, stamp: "", children: <div style={{ display: "flex", fontSize: 84, fontWeight: 700 }}>Matchups</div> });
  }
  const team = (abbr: string) => s.teams.find((t) => t.team === abbr);
  const nick = (abbr: string) => team(abbr)?.nick ?? abbr;
  const final = g.away_score !== null && g.home_score !== null;
  const [edge] = biggestEdges(gameEdges(s, g.away_team, g.home_team, "starters", g.week));
  const side = (abbr: string, score: number | null, dim: boolean) => {
    const t = team(abbr);
    const color = t ? displayColor(t, "dark") : OG_INK_3;
    const ink = dim ? OG_INK_3 : undefined;
    return (
      <div style={{ display: "flex", alignItems: "center", gap: 22 }}>
        <div style={{ width: 16, height: 84, background: color, borderRadius: 4 }} />
        <span style={{ fontSize: 84, fontWeight: 700, letterSpacing: -2, color: ink }}>{nick(abbr)}</span>
        {score !== null && <span style={{ fontSize: 84, fontWeight: 700, marginLeft: 16, color: ink }}>{score}</span>}
      </div>
    );
  };
  const awayDim = final && g.away_score! < g.home_score!;
  const homeDim = final && g.home_score! < g.away_score!;
  return ogCard({
    eyebrow: `Week ${g.week} · ${final ? "Final" : kickoffLabel(g)}`,
    stamp: edge ? `Biggest edge: ${edgeText(edge, nick)}` : "Cap money matched up, position group against position group",
    children: (
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {side(g.away_team, final ? g.away_score : null, awayDim)}
        <span style={{ fontSize: 30, color: OG_INK_3, marginLeft: 38 }}>at</span>
        {side(g.home_team, final ? g.home_score : null, homeDim)}
      </div>
    ),
  });
}
