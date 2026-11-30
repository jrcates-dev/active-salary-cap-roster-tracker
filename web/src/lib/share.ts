import type { Metadata } from "next";

/**
 * Link-preview tags for a page: its title and description, and the share card drawn
 * for it at build time (an og.png beside the page). A page's openGraph replaces the
 * layout's whole, so the site name rides along every time.
 */
export function shareMeta({ title, description, image }: { title: string; description: string; image: string }): Metadata {
  const images = [{ url: image, width: 1200, height: 630, alt: title }];
  return {
    openGraph: { siteName: "Cap Tracker", type: "website", title, description, images },
    twitter: { card: "summary_large_image", title, description, images },
  };
}
