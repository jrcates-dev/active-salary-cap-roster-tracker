import type { Metadata } from "next";
import { Barlow_Condensed, Inter } from "next/font/google";
import { ContractSheet } from "@/components/contract/ContractSheet";
import { BottomTabs } from "@/components/site/BottomTabs";
import { Footer } from "@/components/site/Footer";
import { Header } from "@/components/site/Header";
import { ScrollMemory } from "@/components/site/ScrollMemory";
import { UpdatePill } from "@/components/site/UpdatePill";
import { getSnapshot } from "@/lib/data";
import { shareMeta } from "@/lib/share";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
/** The display face: titles and standalone figures, set like a scoreboard. */
const barlow = Barlow_Condensed({ subsets: ["latin"], weight: ["500", "600", "700"], variable: "--font-barlow", display: "swap" });

/**
 * Share cards need absolute URLs: the deploy sets SITE_ORIGIN (the GitHub Pages host),
 * and image paths resolve under the base path the site is served from.
 */
const SITE_ORIGIN = process.env.SITE_ORIGIN ?? "http://localhost:3000";
const BASE_PATH = process.env.PAGES_BASE_PATH ?? "";

const DESCRIPTION =
  "Where every NFL team's salary cap goes, by unit and position group, and how much of it is on the field this week.";

export const metadata: Metadata = {
  metadataBase: new URL(`${SITE_ORIGIN}${BASE_PATH}/`),
  title: { default: "Cap Tracker", template: "%s · Cap Tracker" },
  ...shareMeta({ title: "Cap Tracker", description: DESCRIPTION, image: "/og.png" }),
  description: DESCRIPTION,
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const snapshot = await getSnapshot();
  return (
    <html lang="en" className={`${inter.variable} ${barlow.variable}`}>
      <body className="flex min-h-screen flex-col pb-[calc(3.5rem+env(safe-area-inset-bottom))] antialiased sm:pb-0">
        <ScrollMemory />
        <Header snapshot={snapshot} />
        <div className="flex-1">{children}</div>
        <Footer snapshot={snapshot} />
        <BottomTabs />
        <ContractSheet />
        {!snapshot.fixture && <UpdatePill builtAt={snapshot.generated_at} />}
      </body>
    </html>
  );
}
