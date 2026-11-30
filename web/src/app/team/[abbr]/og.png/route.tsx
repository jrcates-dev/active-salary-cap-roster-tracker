import { displayColor } from "@/design/tokens";
import { getSnapshot } from "@/lib/data";
import { OG_INK_3, ogCard, ogMoney } from "@/lib/og";

// A 1200×630 PNG written at build time (the site is a static export), named .png so
// the static host serves it as an image.
export const dynamic = "force-static";
export const dynamicParams = false;

export async function generateStaticParams() {
  const s = await getSnapshot();
  return s.teams.map((t) => ({ abbr: t.team }));
}

/** A team's share card: its name in its color, and this week's money on the field and out. */
export async function GET(_req: Request, { params }: { params: Promise<{ abbr: string }> }) {
  const { abbr } = await params;
  const s = await getSnapshot();
  const t = s.teams.find((x) => x.team === abbr);
  const sum = s.summary.find((x) => x.team === abbr);
  const color = t ? displayColor(t, "dark") : OG_INK_3;
  const total = sum ? sum.cap_total - sum.cap_unknown : 0;
  const field = sum ? sum.cap_active + sum.cap_questionable : 0;
  const out = sum ? sum.cap_inactive_week + sum.cap_inactive_season : 0;
  const year = sum?.cap_inactive_year ?? 0;
  const pct = (v: number) => (total > 0 ? `${Math.round((v / total) * 100)}%` : "–");
  const bar = [
    { v: field, c: color },
    { v: out, c: "#e5484d" },
    { v: year, c: "#8e4ec6" },
  ];
  const stats: [string, number][] = [
    ["On the field", field],
    ["Out", out],
    ["Out for season", year],
  ];
  return ogCard({
    eyebrow: `${s.season} · Week ${s.week}`,
    stamp: "Cap money on the field and out, by unit and position group",
    children: (
      <div style={{ display: "flex", flexDirection: "column", gap: 30 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 24 }}>
          <div style={{ width: 18, height: 96, background: color, borderRadius: 4 }} />
          <div style={{ display: "flex", fontSize: 92, fontWeight: 700, letterSpacing: -2 }}>{t?.name ?? abbr}</div>
        </div>
        <div style={{ display: "flex", width: "100%", height: 34, borderRadius: 6, overflow: "hidden", background: "#1d2635" }}>
          {bar.map((b, i) => (
            <div key={i} style={{ width: `${total > 0 ? (b.v / total) * 100 : 0}%`, height: "100%", background: b.c }} />
          ))}
        </div>
        <div style={{ display: "flex", gap: 72 }}>
          {stats.map(([label, v]) => (
            <div key={label} style={{ display: "flex", flexDirection: "column" }}>
              <span style={{ fontSize: 24, color: OG_INK_3 }}>{label}</span>
              <div style={{ display: "flex", alignItems: "baseline", gap: 12 }}>
                <span style={{ fontSize: 52, fontWeight: 700 }}>{ogMoney(v)}</span>
                <span style={{ fontSize: 28, color: OG_INK_3 }}>{pct(v)}</span>
              </div>
            </div>
          ))}
        </div>
      </div>
    ),
  });
}
