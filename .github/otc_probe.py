"""Temporary probe: print the structure of OverTheCap pages, to write a parser from."""

import sys
import time
import urllib.request

from lxml import html

URLS = sys.argv[1:]
UA = "Mozilla/5.0 (compatible; nfl-cap-tracker probe)"


def text(el):
    return " ".join(el.text_content().split())


for url in URLS:
    print("=" * 100)
    print("URL", url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            print("STATUS", r.status, "BYTES", len(body), "TYPE", r.headers.get("content-type"))
    except Exception as exc:  # noqa: BLE001
        print("ERROR", repr(exc))
        continue
    doc = html.fromstring(body)
    print("TITLE", text(doc.find(".//title")) if doc.find(".//title") is not None else None)
    for h in doc.xpath("//h1|//h2|//h3|//h4|//h5")[:60]:
        anc = h.xpath("ancestor::*[@id][1]")
        print("HEAD", h.tag, repr(text(h))[:100], "in#", anc[0].get("id") if anc else None)
    for el in doc.xpath("//*[contains(@class,'cap') or contains(@class,'summary') or contains(@id,'cap')]")[:40]:
        if el.tag in ("table", "tr", "td", "th"):
            continue
        print("CAPEL", el.tag, "id=", el.get("id"), "class=", el.get("class"), repr(text(el))[:200])
    for i, t in enumerate(doc.xpath("//table")):
        anc = t.xpath("ancestor::*[@id][1]")
        prev = t.xpath("preceding::*[self::h2 or self::h3 or self::h4 or self::h5 or self::caption][1]")
        rows = t.xpath(".//tr")
        print("-" * 80)
        print(
            f"TABLE {i} id={t.get('id')} class={t.get('class')} in#={anc[0].get('id') if anc else None}"
            f" prev_heading={repr(text(prev[0]))[:80] if prev else None} rows={len(rows)}"
        )
        for r in rows[:4] + rows[-2:]:
            cells = [text(c)[:30] for c in r.xpath("./th|./td")]
            print("  ROW class=", r.get("class"), cells[:16])
        links = t.xpath(".//a/@href")[:3]
        print("  LINKS", links)
    time.sleep(3)
