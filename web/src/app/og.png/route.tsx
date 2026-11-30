import { getSnapshot } from "@/lib/data";
import { OG_INK_3, ogCard, ogMoney } from "@/lib/og";

// A 1200×630 PNG written at build time (the site is a static export), named .png so
// the static host serves it as an image.
export const dynamic = "force-static";

/** The site's share card, for every page without its own: the league's money on the field this week. */
export async function GET() {
  const s = await getSnapshot();
  const sum = (k: "cap_total" | "cap_active" | "cap_inactive_week" | "cap_inactive_season") => s.summary.reduce((acc, t) => acc + t[k], 0);
  const year = s.summary.reduce((acc, t) => acc + (t.cap_inactive_year ?? 0), 0);
  const dead = s.summary.reduce((acc, t) => acc + (t.dead_money ?? 0), 0);
  // The league page's measure: player cap plus the year's dead money.
  const total = sum("cap_total") + dead;
  const active = sum("cap_active");
  const out = sum("cap_inactive_week") + sum("cap_inactive_season") + year;
  const pct = total > 0 ? ((active / total) * 100).toFixed(1) : "–";
  return ogCard({
    eyebrow: `${s.season} · Week ${s.week}`,
    stamp: "Every NFL team's cap, by unit and position group, and how much of it plays this week",
    children: (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <span style={{ fontSize: 132, fontWeight: 700, letterSpacing: -4, color: "#46a758", lineHeight: 1 }}>{pct}%</span>
        <span style={{ fontSize: 60, fontWeight: 700, letterSpacing: -1 }}>of the NFL cap is active this week</span>
        <span style={{ fontSize: 32, color: OG_INK_3, marginTop: 14 }}>
          {ogMoney(active)} active · {ogMoney(out)} on players out · {ogMoney(dead)} dead money
        </span>
      </div>
    ),
  });
}
