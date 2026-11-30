import type { ReactNode } from "react";
import { ImageResponse } from "next/og";

/** Share cards: what a link to the site shows in a chat or a feed (1200×630). */
export const OG_SIZE = { width: 1200, height: 630 };

const BG = "#0f1623";
const INK = "#f3f5f8";
export const OG_INK_3 = "#8a94a6";

/** The card's frame: the site's dark board, a wordmark, and a line along the bottom. */
export function ogCard({ eyebrow, children, stamp }: { eyebrow: string; children: ReactNode; stamp: string }) {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          background: BG,
          color: INK,
          padding: "56px 64px",
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 26, color: OG_INK_3, letterSpacing: 2 }}>
          <span style={{ color: INK, fontWeight: 700 }}>CAP TRACKER</span>
          <span>{eyebrow.toUpperCase()}</span>
        </div>
        <div style={{ display: "flex", flexDirection: "column", flexGrow: 1, justifyContent: "center" }}>{children}</div>
        <div style={{ display: "flex", fontSize: 24, color: OG_INK_3 }}>{stamp}</div>
      </div>
    ),
    OG_SIZE,
  );
}

/** "$6.4B", "$123.5M", "$980K" for a card, where space is short. */
export function ogMoney(v: number): string {
  if (Math.abs(v) >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (Math.abs(v) >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  if (v === 0) return "$0";
  return `$${Math.round(v / 1e3)}K`;
}
