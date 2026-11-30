"""Temporary probe: can the runner read archived OverTheCap team pages from the Wayback Machine?"""

import json
import time
import urllib.request

from lxml import html

UA = "Mozilla/5.0 (compatible; nfl-cap-tracker probe)"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.status, r.read()


def text(el):
    return " ".join(el.text_content().split())


for page, who in [
    ("overthecap.com/salary-cap/san-francisco-49ers", "Aiyuk"),
    ("overthecap.com/salary-cap/new-orleans-saints", "Reid"),
    ("overthecap.com/player/brandon-aiyuk/8765/", "Aiyuk"),
    ("overthecap.com/salary-cap/atlanta-falcons", "Neuzil"),
]:
    print("=" * 80)
    cdx = (
        "https://web.archive.org/cdx/search/cdx?url=" + page + "&from=20260301&to=20261130"
        "&output=json&filter=statuscode:200&collapse=timestamp:8"
    )
    try:
        st, body = get(cdx)
        rows = json.loads(body or b"[]")
        print("CDX", page, st, len(rows) - 1 if rows else 0)
        for r in rows[1:]:
            print("  ", r[1], r[4], r[2])
    except Exception as exc:  # noqa: BLE001
        print("CDX ERROR", page, repr(exc))
        continue
    snaps = [r[1] for r in rows[1:] if r[1] < "20261110"]
    if not snaps:
        continue
    ts = snaps[-1]
    url = f"https://web.archive.org/web/{ts}id_/https://{page}"
    try:
        st, body = get(url)
        print("SNAP", url, st, len(body))
        doc = html.fromstring(body)
        div = doc.xpath("//div[@id='y2026']")
        print("  y2026 div:", bool(div))
        for t in doc.xpath("//div[@id='y2026']//table"):
            prev = t.xpath("preceding::*[self::h4 or self::h5][1]")
            print("  TABLE", t.get("class"), repr(text(prev[0])) if prev else None, len(t.xpath(".//tr")))
            for r in t.xpath(".//tr"):
                cells = [text(c) for c in r.xpath("./td|./th")]
                if cells and who in cells[0]:
                    print("    HIT", cells[:12], r.xpath(".//a/@href"))
        for t in doc.xpath("//table[contains(@class,'salary-cap-history')]"):
            for r in t.xpath(".//tr"):
                cells = [text(c) for c in r.xpath("./td|./th")]
                if cells and cells[0] in ("2026", "Year"):
                    print("    SEASON", cells)
    except Exception as exc:  # noqa: BLE001
        print("SNAP ERROR", url, repr(exc))
    time.sleep(3)
