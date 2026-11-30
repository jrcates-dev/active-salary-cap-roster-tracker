"""Temporary probe: the structure of archived OverTheCap team pages."""

import re
import time
import urllib.request

from lxml import html

UA = "Mozilla/5.0 (compatible; nfl-cap-tracker probe)"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.status, r.read()


def text(el):
    return " ".join(el.text_content().split())


for ts, page, who in [
    ("20261102144400", "overthecap.com/salary-cap/san-francisco-49ers", "Aiyuk"),
    ("20261020124913", "overthecap.com/salary-cap/new-orleans-saints", "Reid"),
]:
    print("=" * 80)
    url = f"https://web.archive.org/web/{ts}id_/https://{page}"
    try:
        st, body = get(url)
    except Exception as exc:  # noqa: BLE001
        print("ERROR", url, repr(exc))
        continue
    print("SNAP", url, st, len(body))
    print("HEAD BYTES", body[:600])
    doc = html.fromstring(body)
    print("TITLE", [text(t) for t in doc.xpath("//title")])
    print("IDS", [e.get("id") for e in doc.xpath("//*[@id]")][:80])
    for h in doc.xpath("//h1|//h2|//h3|//h4|//h5")[:40]:
        anc = h.xpath("ancestor::*[@id][1]")
        print("HEAD", h.tag, repr(text(h))[:100], "in#", anc[0].get("id") if anc else None)
    for t in doc.xpath("//table"):
        anc = t.xpath("ancestor::*[@id][1]")
        rows = t.xpath(".//tr")
        print("TABLE", t.get("class"), "in#", anc[0].get("id") if anc else None, len(rows))
        for r in rows[:3]:
            print("   ", [text(c)[:25] for c in r.xpath("./th|./td")][:16])
        for r in rows:
            cells = [text(c) for c in r.xpath("./td|./th")]
            if cells and who in cells[0]:
                print("    HIT", cells[:16], r.xpath(".//a/@href"))
    s = body.decode("utf-8", "replace")
    for m in re.finditer(who, s):
        print("CTX", repr(s[max(0, m.start() - 300) : m.start() + 300]))
        break
    for m in re.finditer(r"(ajax|admin-ajax|\.json|fetch\(|wp-json)[^\"']{0,120}", s):
        print("JS", m.group(0)[:160])
    time.sleep(5)
