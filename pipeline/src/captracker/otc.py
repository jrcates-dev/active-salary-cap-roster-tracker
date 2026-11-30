"""OverTheCap, read every day: each team's cap numbers, dead money and totals.

The nflverse contracts file is scraped from OverTheCap's player pages, but it trails
the team pages: a new deal can take days to show up, a released or traded player's
season drops out of it, and it has no dead money or cap space at all. So the daily run
reads OverTheCap's public pages directly, politely (33 pages, a couple of seconds
apart, once a day):

- `https://overthecap.com/salary-cap-space`: every team's cap space, active cap
  spending, dead money and player count (the reconciliation reference);
- `https://overthecap.com/salary-cap/<team>`: the season's cap number for everyone on
  the team's books (active roster, practice squad, reserve lists) and every dead
  money charge.

`fetch` writes one document (`data/otc_<season>.json`), published with the site so
the next run can fall back to it: a page that fails to load or parse keeps the last
good copy, with its older date. The pipeline uses it for:

- the reconciliation reference and the dead money table (`reference_frame`,
  `dead_charges`), in place of the hand-entered CSVs, which stay as the fallback;
- the cap number of anyone the contracts file has not caught up with (`overlay`);
- players who left a team before the cap memory saw them (`archive_backfill`): their
  team's OverTheCap page as the Internet Archive saved it while they were there.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
import time
import zlib
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import polars as pl
from lxml import etree, html

from .config import DATA_DIR

log = logging.getLogger(__name__)

BASE = "https://overthecap.com"
ARCHIVE = "https://web.archive.org"
USER_AGENT = "Mozilla/5.0 (compatible; nfl-cap-tracker; daily, 33 pages)"
# Seconds between requests to one site.
PAUSE = 2.0

# A parsed team page with fewer players than this on its books is a broken page.
MIN_PLAYERS = 40

# The list a player is on, from the heading over his table.
LISTS = {
    "active roster": "active",
    "practice squad": "practice_squad",
    "injured reserve": "injured_reserve",
    "physically unable to perform": "pup",
    "non-football injury": "nfi",
    "suspended": "suspended",
    "exempt": "exempt",
}

ROSTER_MONEY = [
    "base_salary",
    "prorated_bonus",
    "option_bonus",
    "roster_bonus",
    "per_game_roster_bonus",
    "workout_bonus",
    "other_bonus",
    "guaranteed_salary",
]


class ParseError(ValueError):
    """The page is not in the shape this module reads. A ValueError, so one handler
    catches it with the other ways a page can be unreadable (a broken download, gzip
    or markup)."""


# Everything that can go wrong reading one page: a failed download, a bad gzip stream,
# broken markup, or a page not in the shape this module reads.
UNREADABLE = (RuntimeError, ValueError, OSError, EOFError, zlib.error, etree.LxmlError)


def default_path(season: int) -> Path:
    return DATA_DIR / f"otc_{season}.json"


def team_slug(name: str) -> str:
    """'New Orleans Saints' -> 'new-orleans-saints', as OverTheCap's team URLs read."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# --- parsing ------------------------------------------------------------------------


def _parse(content: bytes | str):
    """An HTML document from page bytes. The Internet Archive serves its raw copies
    (`id_` URLs) still gzipped as OverTheCap sent them."""
    if isinstance(content, bytes) and content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)
    return html.fromstring(content)


def _text(el) -> str:
    return " ".join(el.text_content().split())


def money(s: str | None) -> int | None:
    """'$1,234,567' -> 1234567, '($961,818)' -> -961818, '' -> None."""
    if s is None:
        return None
    s = s.strip()
    neg = s.startswith("(") or s.startswith("-")
    digits = re.sub(r"[^0-9]", "", s)
    if not digits:
        return None
    return -int(digits) if neg else int(digits)


def player_id(href: str | None) -> int | None:
    """'/player/alvin-kamara/5653/' -> 5653."""
    m = re.search(r"/player/[^/]+/(\d+)", href or "")
    return int(m.group(1)) if m else None


def _heading(table) -> str:
    prev = table.xpath("preceding::*[self::h4 or self::h5][1]")
    return _text(prev[0]) if prev else ""


def _list_name(heading: str) -> str:
    h = re.sub(r"\(.*?\)", "", heading).strip().lower()
    for key, name in LISTS.items():
        if h.startswith(key):
            return name
    return re.sub(r"[^a-z]+", "_", h).strip("_") or "other"


def _columns(table) -> list[str]:
    """Column labels of a roster table, one per data cell.

    The header is two rows: a cell spanning two columns ("Prorated Bonus") is split by
    the second row ("Signing", "Option"). Labels are lower case, spaces collapsed.
    """
    rows = [r for r in table.xpath(".//tr") if r.xpath("./th")] or table.xpath(".//tr")[:1]
    if not rows:
        raise ParseError("table has no header")
    top = rows[0].xpath("./th|./td")
    subs = [_text(c).lower() for c in rows[1].xpath("./th|./td")] if len(rows) > 1 else []
    out: list[str] = []
    for c in top:
        label = _text(c).lower()
        span = int(c.get("colspan") or 1)
        if span == 1:
            out.append(label)
            continue
        for _ in range(span):
            out.append(f"{label}|{subs.pop(0)}" if subs else label)
    return out


def _find(cols: list[str], *needles: str) -> int | None:
    for i, c in enumerate(cols):
        flat = c.replace(" ", "")
        if all(n.replace(" ", "") in flat for n in needles):
            return i
    return None


def _player_rows(table) -> Iterable[tuple[list[str], str | None]]:
    for r in table.xpath(".//tr"):
        if r.xpath("./th") and not r.xpath("./td"):
            continue
        cells = [_text(c) for c in r.xpath("./td|./th")]
        if not cells or cells[0].upper() == "TOTAL" or cells[0] in ("Player", "Name"):
            continue
        links = r.xpath(".//a/@href")
        yield cells, (links[0] if links else None)


def _roster_table(table, list_name: str) -> list[dict]:
    cols = _columns(table)
    cap = _find(cols, "cap", "number")
    if cap is None:
        raise ParseError(f"no cap number column in {cols}")
    at = {
        "base_salary": _find(cols, "base salary"),
        "prorated_bonus": _find(cols, "prorated", "signing") or _find(cols, "prorated"),
        "option_bonus": _find(cols, "prorated", "option"),
        "roster_bonus": _find(cols, "roster bonus", "regular"),
        "per_game_roster_bonus": _find(cols, "roster bonus", "per game"),
        "workout_bonus": _find(cols, "workout"),
        "other_bonus": _find(cols, "other bonus"),
        "guaranteed_salary": _find(cols, "guaranteed"),
    }
    out = []
    for cells, href in _player_rows(table):
        if len(cells) <= cap:
            continue
        number = money(cells[cap])
        if number is None:
            continue
        row = {"otc_id": player_id(href), "name": cells[0], "list": list_name, "cap_number": number}
        for k, i in at.items():
            row[k] = money(cells[i]) if i is not None and i < len(cells) else None
        out.append(row)
    return out


def _charge_table(table, list_name: str) -> list[dict]:
    """A two-column non-active table: Name, Cap Number."""
    out = []
    for cells, href in _player_rows(table):
        if len(cells) < 2:
            continue
        amount = money(cells[-1])
        if amount is None:
            continue
        out.append(
            {"otc_id": player_id(href), "name": cells[0], "list": list_name, "amount": amount}
        )
    return out


def parse_team_page(content: bytes | str, season: int) -> dict:
    """One team's season from its OverTheCap cap page.

    Returns {"cap_space", "total_liabilities", "roster": [...], "dead": [...]}: one
    roster entry per player on the books (otc_id, name, list, cap_number and the
    breakdown the page shows) and one dead money entry per charge (otc_id, name, amount).
    """
    doc = _parse(content)
    box = doc.xpath(f"//div[@id='y{season}']")
    if not box:
        raise ParseError(f"no {season} section")
    box = box[0]
    totals = (
        _text(box.xpath(".//*[contains(@class,'total-cap-number')]")[0])
        if box.xpath(".//*[contains(@class,'total-cap-number')]")
        else ""
    )

    def total(label: str) -> int | None:
        m = re.search(label + r":\s*(\(?\$[\d,]+\)?)", totals)
        return money(m.group(1)) if m else None

    roster: list[dict] = []
    dead: list[dict] = []
    for t in box.xpath(".//table"):
        cls = t.get("class") or ""
        heading = _heading(t)
        if "contracted-players" in cls:
            roster += _roster_table(t, "active")
        elif "non-active" in cls:
            if heading.lower().startswith("dead money"):
                dead += [
                    {k: v for k, v in r.items() if k != "list"} for r in _charge_table(t, "dead")
                ]
            else:
                name = _list_name(heading)
                roster += [
                    {
                        "otc_id": r["otc_id"],
                        "name": r["name"],
                        "list": name,
                        "cap_number": r["amount"],
                    }
                    for r in _charge_table(t, name)
                ]
    if not roster:
        raise ParseError("no players on the page")
    return {
        "cap_space": total("Team Cap Space"),
        "total_liabilities": total("Total Cap Liabilities"),
        "roster": roster,
        "dead": dead,
    }


def parse_player_seasons(content: bytes | str) -> list[dict]:
    """The Season History table on a player page: year, team (nickname), cap_number."""
    doc = _parse(content)
    tables = doc.xpath("//table[contains(@class,'salary-cap-history')]")
    if not tables:
        raise ParseError("no season history table")
    cols = _columns(tables[0])
    i_year, i_team, i_cap = _find(cols, "year"), _find(cols, "team"), _find(cols, "cap", "number")
    if None in (i_year, i_team, i_cap):
        raise ParseError(f"season history columns not found in {cols}")
    out = []
    for r in tables[0].xpath(".//tr"):
        cells = [_text(c) for c in r.xpath("./td|./th")]
        if len(cells) <= max(i_year, i_team, i_cap) or not cells[i_year].isdigit():
            continue
        cap = money(cells[i_cap])
        if cap is not None:
            out.append({"year": int(cells[i_year]), "team": cells[i_team], "cap_number": cap})
    return out


def parse_cap_space(content: bytes | str, season: int) -> tuple[int | None, dict[str, dict]]:
    """The league cap space table: (base cap, {nickname: team figures})."""
    doc = _parse(content)
    box = doc.xpath(f"//div[@id='season-{season}']")
    if not box:
        raise ParseError(f"no {season} section")
    box = box[0]
    base = None
    for h in box.xpath(".//h4|.//h3|.//h5"):
        m = re.search(r"Base Salary Cap:\s*(\$[\d,]+)", _text(h))
        if m:
            base = money(m.group(1))
    tables = box.xpath(".//table")
    if not tables:
        raise ParseError("no cap space table")
    table = tables[0]
    header = [_text(c).lower() for c in table.xpath(".//tr[1]/th|.//tr[1]/td")]

    def col(*names: str) -> int:
        for n in names:
            for i, h in enumerate(header):
                if h == n:
                    return i
        raise ParseError(f"no {names[0]} column in {header}")

    i_team, i_space = col("team"), col("cap space")
    i_eff = col("effective cap space")
    i_n, i_active, i_dead = col("#", "players"), col("active cap spending"), col("dead money")
    teams: dict[str, dict] = {}
    for r in table.xpath(".//tr")[1:]:
        cells = [_text(c) for c in r.xpath("./td|./th")]
        if len(cells) <= max(i_team, i_space, i_eff, i_n, i_active, i_dead):
            continue
        teams[cells[i_team]] = {
            "cap_space": money(cells[i_space]),
            "effective_cap_space": money(cells[i_eff]),
            "players": int(re.sub(r"\D", "", cells[i_n]) or 0),
            "active_cap_spending": money(cells[i_active]),
            "dead_money": money(cells[i_dead]),
        }
    return base, teams


# --- fetching -----------------------------------------------------------------------


def _client() -> httpx.Client:
    return httpx.Client(follow_redirects=True, timeout=60, headers={"User-Agent": USER_AGENT})


def _get(client: httpx.Client, url: str, tries: int = 3) -> bytes:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            r = client.get(url)
            r.raise_for_status()
            return r.content
        except httpx.HTTPError as exc:
            last = exc
            time.sleep(PAUSE * (attempt + 1))
    raise RuntimeError(f"could not read {url}: {last}") from last


def read(path: Path | None) -> dict | None:
    if path is None or not path.exists():
        return None
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        log.warning("OverTheCap file at %s is unreadable; ignoring it", path)
        return None
    return doc if isinstance(doc, dict) and doc.get("teams") is not None else None


def write(doc: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, separators=(",", ":")))


def age_hours(doc: dict | None, now: datetime | None = None) -> float | None:
    """Hours since the oldest part of `doc` was read, or None without one."""
    if not doc:
        return None
    stamps = [doc.get("league_as_of")] + [t.get("as_of") for t in doc.get("teams", {}).values()]
    try:
        oldest = min(datetime.fromisoformat(s) for s in stamps if s)
    except ValueError:
        return None
    return ((now or datetime.now(UTC)) - oldest).total_seconds() / 3600


def fetch(
    season: int,
    teams: pl.DataFrame,
    previous: dict | None = None,
    *,
    get: Callable[[str], bytes] | None = None,
    pause: float = PAUSE,
    now: datetime | None = None,
) -> dict:
    """Read the league cap space page and every team's cap page.

    `teams` is `teams.load_teams()` (team, name, nick). A page that fails keeps the copy
    in `previous` (if its season matches), and its failure is listed under `errors`.
    """
    stamp = (now or datetime.now(UTC)).isoformat(timespec="seconds")
    prev = previous if previous and previous.get("season") == season else {}
    client = None
    if get is None:
        client = _client()

        def get(url: str) -> bytes:
            return _get(client, url)

    nick_to_abbr = dict(zip(teams["nick"], teams["team"], strict=True))
    errors: list[str] = []
    doc: dict = {
        "season": season,
        "source": "overthecap.com",
        "fetched_at": stamp,
        "base_cap": prev.get("base_cap"),
        "league_as_of": prev.get("league_as_of"),
        "league": prev.get("league", {}),
        "teams": dict(prev.get("teams", {})),
        "archived": prev.get("archived", []),
        "archive_tried": prev.get("archive_tried", {}),
        "errors": errors,
    }
    try:
        base, league = parse_cap_space(get(f"{BASE}/salary-cap-space"), season)
        by_abbr = {nick_to_abbr[n]: v for n, v in league.items() if n in nick_to_abbr}
        if len(by_abbr) != len(nick_to_abbr):
            missing = sorted(set(nick_to_abbr.values()) - set(by_abbr))
            raise ParseError(f"cap space table is missing {missing}")
        doc.update(base_cap=base, league=by_abbr, league_as_of=stamp)
    except UNREADABLE as exc:
        errors.append(f"salary-cap-space: {exc}")
        log.warning("OverTheCap cap space page: %s", exc)

    for row in teams.select("team", "name").iter_rows(named=True):
        time.sleep(pause)
        url = f"{BASE}/salary-cap/{team_slug(row['name'])}"
        try:
            page = parse_team_page(get(url), season)
            if len(page["roster"]) < MIN_PLAYERS:
                raise ParseError(f"only {len(page['roster'])} players")
            doc["teams"][row["team"]] = {"as_of": stamp, **page}
        except UNREADABLE as exc:
            errors.append(f"{row['team']}: {exc}")
            log.warning("OverTheCap %s page: %s", row["team"], exc)
    if client is not None:
        client.close()
    return doc


# --- what the pipeline reads --------------------------------------------------------


def as_of_date(stamp: str | None) -> str | None:
    """The day (UTC) an ISO timestamp falls on."""
    if not stamp:
        return None
    return datetime.fromisoformat(stamp).date().isoformat()


def reference_frame(doc: dict | None, teams: pl.DataFrame) -> pl.DataFrame | None:
    """The reconciliation reference (`reconcile.load_reference`'s shape) from the league
    cap space table, or None when the document has no full table."""
    if not doc or len(doc.get("league", {})) < teams.height:
        return None
    nick = dict(zip(teams["team"], teams["nick"], strict=True))
    as_of = as_of_date(doc.get("league_as_of"))
    rows = [
        {
            "team": abbr,
            "nick": nick.get(abbr),
            "cap_space": v["cap_space"],
            "active_cap_spending": v["active_cap_spending"],
            "dead_money": v["dead_money"],
            "players": v["players"],
            "source": "overthecap.com/salary-cap-space (read by the pipeline)",
            "as_of": as_of,
        }
        for abbr, v in sorted(doc["league"].items())
    ]
    return pl.DataFrame(rows).with_columns(
        pl.col(c).cast(pl.Int64)
        for c in ("cap_space", "active_cap_spending", "dead_money", "players")
    )


def _otc_index(contracts: pl.DataFrame) -> pl.DataFrame:
    """otc_id -> gsis_id and position, from each player's newest deal."""
    return (
        contracts.filter(pl.col("otc_id").is_not_null())
        .sort("year_signed", descending=True, nulls_last=True)
        .unique("otc_id", keep="first")
        .select(pl.col("otc_id").cast(pl.Int64), "gsis_id", "position")
    )


def dead_charges(doc: dict | None, contracts: pl.DataFrame, min_amount: int) -> list[dict] | None:
    """Each team's dead money charges (`reconcile.load_dead_charges`' shape), from the
    team pages, or None when the document has no team pages."""
    if not doc or not doc.get("teams"):
        return None
    pos = {r["otc_id"]: r["position"] for r in _otc_index(contracts).iter_rows(named=True)}
    out = [
        {"team": abbr, "name": d["name"], "pos": pos.get(d["otc_id"]), "amount": int(d["amount"])}
        for abbr, t in doc["teams"].items()
        for d in t.get("dead", [])
        if int(d["amount"]) >= min_amount
    ]
    return sorted(out, key=lambda c: (c["team"], -c["amount"]))


def _norm(name: str | None) -> str:
    s = re.sub(r"[^a-z ]", "", (name or "").lower())
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", s)
    return " ".join(s.split())


def roster_frame(
    doc: dict | None, contracts: pl.DataFrame, roster: pl.DataFrame, season: int
) -> pl.DataFrame:
    """Everyone on a team's books on OverTheCap's pages, with his gsis_id.

    The id comes from the contracts file (by OverTheCap id), or else from the team's
    weekly roster by name. Columns: team, gsis_id, otc_id, name, list, cap_number and
    the breakdown (null where the page shows none).
    """
    schema = {
        "team": pl.String,
        "otc_id": pl.Int64,
        "name": pl.String,
        "list": pl.String,
        "cap_number": pl.Int64,
        **{c: pl.Int64 for c in ROSTER_MONEY},
    }
    rows = [
        {"team": abbr, **{k: p.get(k) for k in schema if k != "team"}}
        for abbr, t in (doc or {}).get("teams", {}).items()
        for p in t.get("roster", [])
    ]
    df = pl.DataFrame(rows, schema=schema)
    by_id = _otc_index(contracts).select("otc_id", pl.col("gsis_id").alias("_gsis_id"))
    names = (
        roster.filter(pl.col("season") == season)
        .select("team", "gsis_id", pl.col("full_name").alias("_n"))
        .drop_nulls()
        .unique()
        .with_columns(pl.col("_n").map_elements(_norm, return_dtype=pl.String).alias("_key"))
        .unique(["team", "_key"], keep="first")
        .select("team", "_key", pl.col("gsis_id").alias("_gsis_name"))
    )
    return (
        df.join(by_id, on="otc_id", how="left")
        .with_columns(pl.col("name").map_elements(_norm, return_dtype=pl.String).alias("_key"))
        .join(names, on=["team", "_key"], how="left")
        .with_columns(pl.coalesce("_gsis_id", "_gsis_name").alias("gsis_id"))
        .drop("_gsis_id", "_gsis_name", "_key")
        .unique(["team", "gsis_id", "otc_id"], keep="first", maintain_order=True)
    )


def overlay(
    contract_rows: pl.DataFrame,
    otc_roster: pl.DataFrame,
    contracts: pl.DataFrame,
    season: int,
    nick_to_abbr: dict[str, str],
) -> tuple[pl.DataFrame, dict[str, int]]:
    """OverTheCap's team page figure for every player on its pages, over the file's.

    `contract_rows` are the season's cap rows (contract, derived). A player the team
    page lists:

    - with a row from the contracts file at a different cap number (a new deal or
      restructure the file has not caught up with) takes the page's figures;
    - with a derived row (a new deal the file has no seasons for) takes the page's
      figures instead of the derivation;
    - with no row for that team at all (a signing the file has not caught up with)
      gets one, filled from his newest deal in the file where there is one.

    Rows from the page are `cap_source = "contract"`: OverTheCap's charge for the season,
    prorated for mid-season signings, like any row from the file. Returns the rows and
    counts of what changed.
    """
    page = otc_roster.filter(pl.col("gsis_id").is_not_null()).unique(
        ["team", "gsis_id"], keep="first", maintain_order=True
    )
    counts = {"repriced": 0, "derived_replaced": 0, "added": 0}
    if page.is_empty():
        return contract_rows, counts
    money_cols = [c for c in ROSTER_MONEY if c in contract_rows.columns]
    keyed = contract_rows.with_row_index("_i")
    hit = keyed.join(
        page.select(
            "team",
            "gsis_id",
            pl.col("cap_number").alias("_cap"),
            *[pl.col(c).alias(f"_{c}") for c in money_cols],
        ),
        on=["team", "gsis_id"],
        how="inner",
    )
    derived = hit.filter(pl.col("cap_source") == "derived_rookie_scale")
    changed = hit.filter(
        (pl.col("cap_source") == "contract") & (pl.col("cap_number") != pl.col("_cap"))
    )
    counts["derived_replaced"] = derived.height
    counts["repriced"] = changed.height
    swap = pl.concat([derived, changed])
    if not swap.is_empty():
        for r in changed.head(10).iter_rows(named=True):
            log.info(
                "OverTheCap team page reprices %s (%s): %s -> %s",
                r["player_name"],
                r["team"],
                f"{r['cap_number']:,}",
                f"{r['_cap']:,}",
            )
        updated = swap.with_columns(
            pl.col("_cap").alias("cap_number"),
            *[pl.coalesce(f"_{c}", pl.lit(0)).cast(pl.Int64).alias(c) for c in money_cols],
            pl.lit("contract").alias("cap_source"),
            pl.lit(False).alias("ir_split"),
        ).select(keyed.columns)
        keyed = pl.concat([keyed.join(swap.select("_i"), on="_i", how="anti"), updated]).sort("_i")
    have = contract_rows.select("team", "gsis_id").drop_nulls()
    new = page.join(have, on=["team", "gsis_id"], how="anti")
    out = keyed.drop("_i")
    if not new.is_empty():
        counts["added"] = new.height
        latest = (
            contracts.filter(pl.col("gsis_id").is_not_null())
            .sort("year_signed", descending=True, nulls_last=True)
            .unique("gsis_id", keep="first")
            .select(
                "gsis_id",
                pl.col("position").alias("contract_position"),
                pl.col("team").alias("contract_team_label"),
                "player_page",
                "year_signed",
                pl.col("years").alias("contract_years"),
                (pl.col("value") * 1_000_000).round(0).cast(pl.Int64).alias("contract_value"),
                (pl.col("apy") * 1_000_000).round(0).cast(pl.Int64).alias("contract_apy"),
                (pl.col("guaranteed") * 1_000_000)
                .round(0)
                .cast(pl.Int64)
                .alias("contract_guaranteed"),
                "apy_cap_pct",
            )
        )
        added = new.join(latest, on="gsis_id", how="left").with_columns(
            pl.lit(season).cast(pl.Int32).alias("season"),
            pl.col("name").alias("player_name"),
            *[pl.col(c).fill_null(0) for c in money_cols],
            pl.lit("contract").alias("cap_source"),
            pl.lit(False).alias("ir_split"),
        )
        for c, dtype in contract_rows.schema.items():
            if c not in added.columns:
                added = added.with_columns(pl.lit(None, dtype=dtype).alias(c))
        out = pl.concat([out, added.select(contract_rows.columns).cast(contract_rows.schema)])
    return out, counts


# --- archived team pages ------------------------------------------------------------

ARCHIVE_RETRY_DAYS = 7
# The Internet Archive answers in seconds to minutes; one run spends at most this much.
ARCHIVE_MAX_PAGES = 120
ARCHIVE_MAX_SECONDS = 600
ARCHIVE_TIMEOUT = 45
# Archived pages tried per team, newest first.
ARCHIVE_TRIES_PER_TEAM = 3


def _week_dates(games: pl.DataFrame, season: int) -> dict[int, str]:
    """Week -> the day its first game was played."""
    return {
        int(r["week"]): str(r["first"])
        for r in games.filter((pl.col("season") == season) & (pl.col("game_type") == "REG"))
        .group_by("week")
        .agg(pl.col("gameday").cast(pl.String).min().alias("first"))
        .iter_rows(named=True)
    }


def archive_snapshots(get: Callable[[str], bytes], url: str, start: str, end: str) -> list[str]:
    """Timestamps of the Internet Archive's good copies of `url` between two days."""
    q = (
        f"{ARCHIVE}/cdx/search/cdx?url={url}&from={start.replace('-', '')}"
        f"&to={end.replace('-', '')}&output=json&filter=statuscode:200&collapse=timestamp:10"
    )
    rows = json.loads(get(q) or b"[]")
    return sorted(r[1] for r in rows[1:]) if rows else []


def archive_backfill(
    doc: dict,
    unpriced: list[dict],
    games: pl.DataFrame,
    teams: pl.DataFrame,
    contracts: pl.DataFrame,
    season: int,
    *,
    get: Callable[[str], bytes] | None = None,
    today: date | None = None,
    pause: float = PAUSE,
    max_pages: int = ARCHIVE_MAX_PAGES,
    max_seconds: float = ARCHIVE_MAX_SECONDS,
) -> list[dict]:
    """Cap numbers for departed players nothing else prices, from archived team pages.

    `unpriced` is `departed.departed_rows`' list (team, gsis_id, name, last_week),
    largest deal first. For each team, the archived copies of its OverTheCap page from
    before each player's release are read newest first; a player listed on one gets the
    cap number shown there. What is found is added to `doc["archived"]` (kept across
    runs, read by `departed.departed_rows` like the hand table); a player not found is
    not tried again for ARCHIVE_RETRY_DAYS. The Internet Archive is slow, so a run stops
    after `max_pages` requests or `max_seconds` and leaves the rest for the next run.
    Returns the rows found this run.
    """
    today = today or datetime.now(UTC).date()
    tried: dict[str, str] = doc.setdefault("archive_tried", {})
    have = {(a["team"], a["gsis_id"]) for a in doc.setdefault("archived", [])}

    def due(u: dict) -> bool:
        last = tried.get(f"{u['team']}|{u['gsis_id']}")
        return not last or date.fromisoformat(last) <= today - timedelta(days=ARCHIVE_RETRY_DAYS)

    todo = [u for u in unpriced if (u["team"], u["gsis_id"]) not in have and due(u)]
    if not todo:
        return []
    client = None
    if get is None:
        client = httpx.Client(
            follow_redirects=True, timeout=ARCHIVE_TIMEOUT, headers={"User-Agent": USER_AGENT}
        )

        def get(url: str) -> bytes:
            return _get(client, url, tries=2)

    weeks = _week_dates(games, season)
    names = dict(zip(teams["team"], teams["name"], strict=True))
    nicks = dict(zip(teams["team"], teams["nick"], strict=True))
    otc_ids = {
        r["gsis_id"]: r["otc_id"]
        for r in _otc_index(contracts).drop_nulls("gsis_id").iter_rows(named=True)
    }
    player_pages = {
        r["gsis_id"]: r["player_page"]
        for r in contracts.filter(
            pl.col("gsis_id").is_not_null() & pl.col("player_page").is_not_null()
        )
        .sort("year_signed", descending=True, nulls_last=True)
        .unique("gsis_id", keep="first")
        .select("gsis_id", "player_page")
        .iter_rows(named=True)
    }
    season_open = f"{season}-03-01"
    found: list[dict] = []
    started = time.monotonic()
    pages = 0

    def spent() -> bool:
        return pages >= max_pages or time.monotonic() - started > max_seconds

    # A copy must predate his release: the first game of the week after his last.
    def before(p: dict) -> str:
        return weeks.get(int(p["last_week"]) + 1) or today.isoformat()

    by_team: dict[str, list[dict]] = {}
    for u in todo:  # largest deal first, so the biggest gaps are filled first
        by_team.setdefault(u["team"], []).append(u)
    for team, players in by_team.items():
        if spent():
            break
        url = f"overthecap.com/salary-cap/{team_slug(names[team])}"
        try:
            pages += 1
            snaps = archive_snapshots(get, url, season_open, max(before(p) for p in players))
        except (RuntimeError, ValueError) as exc:
            log.warning("archive lookup for %s failed: %s", team, exc)
            continue
        cache: dict[str, dict | None] = {}
        for p in sorted(players, key=lambda p: -int(p["last_week"])):
            oid = otc_ids.get(p["gsis_id"])
            ok = [ts for ts in snaps if f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" < before(p)]
            hit = None
            ts = ""
            complete = True
            for ts in list(reversed(ok))[:ARCHIVE_TRIES_PER_TEAM]:
                if ts not in cache:
                    if spent():
                        complete = False
                        break
                    time.sleep(pause)
                    pages += 1
                    try:
                        cache[ts] = parse_team_page(
                            get(f"{ARCHIVE}/web/{ts}id_/https://{url}"), season
                        )
                    except UNREADABLE as exc:
                        log.info("archived %s page %s unreadable: %s", team, ts, exc)
                        cache[ts] = None
                page = cache[ts]
                if page is None:
                    continue
                hit = next(
                    (
                        r
                        for r in page["roster"]
                        if (oid is not None and r["otc_id"] == oid)
                        or _norm(r["name"]) == _norm(p["name"])
                    ),
                    None,
                )
                if hit is not None:
                    break
            source = f"web.archive.org/web/{ts}/https://{url}"
            # No copy of the team page lists him: his own player page, which carries
            # this season's row until his release.
            if hit is None and complete and p["gsis_id"] in player_pages:
                page_url = re.sub(r"^https?://", "", player_pages[p["gsis_id"]]).rstrip("/") + "/"
                try:
                    pages += 1
                    shots = archive_snapshots(get, page_url, season_open, before(p))
                except (RuntimeError, ValueError) as exc:
                    log.info("archive lookup for %s failed: %s", page_url, exc)
                    shots = []
                    complete = False
                for shot in list(reversed(shots))[:2]:
                    if spent():
                        complete = False
                        break
                    time.sleep(pause)
                    pages += 1
                    try:
                        seasons = parse_player_seasons(
                            get(f"{ARCHIVE}/web/{shot}id_/https://{page_url}")
                        )
                    except UNREADABLE as exc:
                        log.info("archived %s page %s unreadable: %s", page_url, shot, exc)
                        continue
                    row = next(
                        (r for r in seasons if r["year"] == season and r["team"] == nicks[team]),
                        None,
                    )
                    if row is not None:
                        hit = row
                        source = f"web.archive.org/web/{shot}/https://{page_url}"
                        break
            if hit is None:
                if complete:
                    tried[f"{team}|{p['gsis_id']}"] = today.isoformat()
                continue
            row = {
                "team": team,
                "gsis_id": p["gsis_id"],
                "player": p["name"],
                "cap_number": int(hit["cap_number"]),
                "source": source,
                "checked": today.isoformat(),
            }
            found.append(row)
            doc["archived"].append(row)
    if client is not None:
        client.close()
    return found
