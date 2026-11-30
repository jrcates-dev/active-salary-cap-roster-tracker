"""OverTheCap pages: parsing, the daily read's fallbacks, the overlay and the archive."""

import gzip
import json
from datetime import UTC, date, datetime

import polars as pl
import pytest

from captracker import contracts, departed, health, otc

TEAMS = pl.DataFrame(
    {
        "team": ["NE", "PIT"],
        "name": ["New England Patriots", "Pittsburgh Steelers"],
        "nick": ["Patriots", "Steelers"],
    }
)
NICKS = {"Patriots": "NE", "Steelers": "PIT"}


def _cap_row(name, pid, cap, base="$1,005,000", bonus="$0", gtd="$0"):
    return (
        f'<tr><td><a href="/player/{name.lower().replace(" ", "-")}/{pid}/">{name}</a></td>'
        f"<td>{base}</td><td>{bonus}</td><td>$0</td><td>$0</td><td>$0</td><td>$0</td>"
        f"<td>$0</td><td></td><td>{gtd}</td><td></td><td>{cap}</td><td></td>"
        "<td>$0$0</td><td>($1)($1)</td></tr>"
    )


def _charges(heading, rows):
    body = "".join(
        f'<tr><td><a href="/player/x/{pid}/">{name}</a></td><td>{amount}</td></tr>'
        for name, pid, amount in rows
    )
    return (
        f"<h5>{heading}</h5><table class='salary-cap-table non-active'>"
        f"<tr><th>Name</th><th>Cap Number</th></tr>{body}<tr><td>TOTAL</td><td>$9</td></tr>"
        "</table>"
    )


def team_page(players, *, dead=(), squad=(), ir=(), cap_space="$7,386,606"):
    """A team cap page in OverTheCap's layout, with a later season that must be ignored."""
    head = (
        "<tr><th>Player</th><th>Base Salary</th><th colspan='2'>Prorated Bonus</th>"
        "<th colspan='2'>Roster Bonus</th><th>Workout Bonus</th><th>Other Bonus</th><th></th>"
        "<th>Guaranteed Salary</th><th></th><th>CapNumber</th><th></th>"
        "<th colspan='2'>Dead Money &amp; Cap Savings Cut (Pre/Post June 1)</th></tr>"
        "<tr><th>Signing</th><th>Option</th><th>Regular</th><th>Per Game</th></tr>"
    )
    rows = "".join(_cap_row(*p) for p in players)
    return (
        "<html><body><div id='content'><h3>Team</h3>"
        "<div id='y2026' class='salary-cap-container'>"
        "<div class='total-cap-number'>Total Cap Liabilities: $309,335,943Top 51: "
        f"$170,045,165Team Cap Space: {cap_space}</div>"
        f"<h4>Active Roster ({len(players)} total)</h4>"
        f"<table class='salary-cap-table contracted-players'>{head}{rows}</table>"
        "<h4>Non-Active Roster Cap Charges</h4>"
        + _charges("Dead Money", dead)
        + _charges("Practice Squad", squad)
        + _charges("Injured Reserve", ir)
        + "</div><div id='y2027'><h4>Active Roster (1 total)</h4>"
        f"<table class='salary-cap-table contracted-players'>{head}"
        + _cap_row("Future Guy", 77, "$5")
        + "</table></div></div></body></html>"
    )


def cap_space_page(rows):
    body = "".join(
        f"<tr class='sortable'><td><a>{nick}</a></td><td>{space}</td><td>{space}</td>"
        f"<td>{n}</td><td>{active}</td><td>{dead}</td></tr>"
        for nick, space, n, active, dead in rows
    )
    return (
        "<html><body><div id='season-2026' class='salary-cap-space-container'>"
        "<h4>Base Salary Cap: $301,200,000</h4><table class='sortable salary-cap-space-table'>"
        "<tr><th>Team</th><th>Cap Space</th><th>Effective Cap Space</th><th>#</th>"
        f"<th>Active Cap Spending</th><th>Dead Money</th></tr>{body}</table></div>"
        "<div id='season-2027'><table><tr><th>Team</th></tr></table></div></body></html>"
    )


LEAGUE = cap_space_page(
    [
        ("Patriots", "$2,365,542", 79, "$281,365,743", "$17,838,798"),
        ("Steelers", "($961,818)", 81, "$280,511,664", "$26,749,958"),
    ]
)


def test_money_reads_dollars_and_parenthesized_negatives():
    assert otc.money("$1,234,567") == 1_234_567
    assert otc.money("($961,818)") == -961_818
    assert otc.money("") is None
    assert otc.player_id("/player/alvin-kamara/5653/") == 5653
    assert otc.team_slug("San Francisco 49ers") == "san-francisco-49ers"


def test_team_page_reads_this_seasons_books_and_dead_money():
    page = otc.parse_team_page(
        team_page(
            [("Alvin Kamara", 5653, "$11,378,471", "$6,000,000", "$10,033,471", "$3,500,000")],
            dead=[("Derek Carr", 2975, "$36,674,000"), ("Trey Palmer", 11, "$100,000")],
            squad=[("Zamir White", 10167, "$399,722")],
            ir=[("Bryan Bresee", 10853, "$3,902,039")],
        ),
        2026,
    )
    assert page["cap_space"] == 7_386_606
    assert page["total_liabilities"] == 309_335_943
    kamara = page["roster"][0]
    assert kamara["otc_id"] == 5653
    assert kamara["cap_number"] == 11_378_471
    assert kamara["base_salary"] == 6_000_000
    assert kamara["prorated_bonus"] == 10_033_471
    assert kamara["guaranteed_salary"] == 3_500_000
    lists = {p["name"]: p["list"] for p in page["roster"]}
    assert lists == {
        "Alvin Kamara": "active",
        "Zamir White": "practice_squad",
        "Bryan Bresee": "injured_reserve",
    }
    assert "Future Guy" not in lists
    assert [(d["name"], d["amount"]) for d in page["dead"]] == [
        ("Derek Carr", 36_674_000),
        ("Trey Palmer", 100_000),
    ]


def test_team_page_without_the_season_is_a_parse_error():
    with pytest.raises(otc.ParseError):
        otc.parse_team_page("<html><body><div id='y2025'></div></body></html>", 2026)


def test_cap_space_page():
    base, teams = otc.parse_cap_space(LEAGUE, 2026)
    assert base == 301_200_000
    assert teams["Steelers"] == {
        "cap_space": -961_818,
        "effective_cap_space": -961_818,
        "players": 81,
        "active_cap_spending": 280_511_664,
        "dead_money": 26_749_958,
    }


def _roster(n, cap="$1,000,000"):
    return [(f"Player {i}", 1000 + i, cap) for i in range(n)]


def _getter(pages, fail=()):
    def get(url):
        if any(f in url for f in fail):
            raise RuntimeError(f"could not read {url}")
        for key, body in pages.items():
            if url.endswith(key):
                return body.encode()
        raise RuntimeError(f"no page {url}")

    return get


def test_fetch_keeps_the_last_good_copy_of_a_page_that_fails():
    pages = {
        "/salary-cap-space": LEAGUE,
        "/new-england-patriots": team_page(_roster(45)),
        "/pittsburgh-steelers": team_page(_roster(45)),
    }
    now = datetime(2026, 11, 29, 8, tzinfo=UTC)
    first = otc.fetch(2026, TEAMS, get=_getter(pages), pause=0, now=now)
    assert first["errors"] == []
    assert set(first["teams"]) == {"NE", "PIT"}
    assert first["league"]["PIT"]["cap_space"] == -961_818

    later = datetime(2026, 11, 30, 8, tzinfo=UTC)
    second = otc.fetch(
        2026, TEAMS, first, get=_getter(pages, fail=["steelers"]), pause=0, now=later
    )
    assert second["teams"]["PIT"]["as_of"] == first["teams"]["PIT"]["as_of"]
    assert second["teams"]["NE"]["as_of"] == later.isoformat(timespec="seconds")
    assert len(second["errors"]) == 1 and second["errors"][0].startswith("PIT")
    assert otc.age_hours(second, later) == pytest.approx(24)


def test_fetch_rejects_a_page_with_too_few_players():
    pages = {
        "/salary-cap-space": LEAGUE,
        "/new-england-patriots": team_page(_roster(3)),
        "/pittsburgh-steelers": team_page(_roster(45)),
    }
    doc = otc.fetch(2026, TEAMS, get=_getter(pages), pause=0)
    assert set(doc["teams"]) == {"PIT"}
    assert "only 3 players" in doc["errors"][0]


def test_reference_frame_and_dead_charges(contracts_df):
    doc = {
        "season": 2026,
        "league_as_of": "2026-11-30T07:31:00+00:00",
        "league": {
            "NE": {"cap_space": 1, "active_cap_spending": 2, "dead_money": 3, "players": 80},
            "PIT": {"cap_space": -4, "active_cap_spending": 5, "dead_money": 6, "players": 81},
        },
        "teams": {
            "NE": {"dead": [{"otc_id": 1, "name": "Star QB", "amount": 5_000_000}]},
            "PIT": {"dead": [{"otc_id": 9, "name": "Small", "amount": 50_000}]},
        },
    }
    ref = otc.reference_frame(doc, TEAMS)
    assert ref.filter(pl.col("team") == "PIT").row(0, named=True)["cap_space"] == -4
    assert ref["as_of"][0] == "2026-11-30"
    charges = otc.dead_charges(doc, contracts_df, 100_000)
    assert charges == [{"team": "NE", "name": "Star QB", "pos": "QB", "amount": 5_000_000}]
    assert otc.reference_frame({"league": {"NE": {}}}, TEAMS) is None


def _weekly(rows):
    return pl.DataFrame(
        [{"season": 2026, "team": t, "gsis_id": g, "full_name": n} for t, g, n in rows],
        schema={
            "season": pl.Int32,
            "team": pl.String,
            "gsis_id": pl.String,
            "full_name": pl.String,
        },
    )


def test_overlay_reprices_adds_and_replaces_derived_rows(contracts_df):
    cy = contracts.contract_years(contracts_df, 2026, {"Patriots": "NE", "Packers": "GB"})
    qb = cy.filter(pl.col("gsis_id") == "00-QB").row(0, named=True)
    doc = {
        "teams": {
            "NE": {
                "roster": [
                    # The file's figure, unchanged.
                    {
                        "otc_id": 1,
                        "name": "Star QB",
                        "list": "active",
                        "cap_number": qb["cap_number"],
                    },
                    # A restructure the file has not caught up with.
                    {
                        "otc_id": 4,
                        "name": "Kicker",
                        "list": "active",
                        "cap_number": 2_500_000,
                        "base_salary": 1_500_000,
                        "prorated_bonus": 1_000_000,
                    },
                    # A signing the file does not have: matched by name on the roster.
                    {
                        "otc_id": 555,
                        "name": "New Guy Jr.",
                        "list": "practice_squad",
                        "cap_number": 300_000,
                    },
                ]
            }
        }
    }
    page = otc.roster_frame(doc, contracts_df, _weekly([("NE", "00-NEW", "New Guy")]), 2026)
    out, counts = otc.overlay(cy, page, contracts_df, 2026, NICKS)
    assert counts == {"repriced": 1, "derived_replaced": 0, "added": 1}
    k = out.filter(pl.col("gsis_id") == "00-K").row(0, named=True)
    assert (k["cap_number"], k["base_salary"], k["prorated_bonus"]) == (
        2_500_000,
        1_500_000,
        1_000_000,
    )
    new = out.filter(pl.col("gsis_id") == "00-NEW").row(0, named=True)
    assert (new["team"], new["cap_number"], new["cap_source"]) == ("NE", 300_000, "contract")
    assert out.filter(pl.col("gsis_id") == "00-QB")["cap_number"][0] == qb["cap_number"]
    assert out.height == cy.height + 1


def test_overlay_replaces_a_derived_figure(contracts_df):
    cy = contracts.contract_years(contracts_df, 2026, {"Patriots": "NE", "Packers": "GB"})
    cy = cy.with_columns(
        pl.when(pl.col("gsis_id") == "00-K")
        .then(pl.lit("derived_rookie_scale"))
        .otherwise(pl.col("cap_source"))
        .alias("cap_source")
    )
    doc = {
        "teams": {
            "NE": {
                "roster": [{"otc_id": 4, "name": "Kicker", "list": "active", "cap_number": 900_000}]
            }
        }
    }
    page = otc.roster_frame(doc, contracts_df, _weekly([]), 2026)
    out, counts = otc.overlay(cy, page, contracts_df, 2026, NICKS)
    assert counts["derived_replaced"] == 1
    k = out.filter(pl.col("gsis_id") == "00-K").row(0, named=True)
    assert (k["cap_number"], k["cap_source"]) == (900_000, "contract")


def _games():
    return pl.DataFrame(
        {
            "season": [2026] * 3,
            "game_type": ["REG"] * 3,
            "week": [9, 10, 11],
            "gameday": ["2026-11-05", "2026-11-12", "2026-11-19"],
        }
    )


def test_archive_backfill_reads_the_newest_copy_from_before_the_release(contracts_df):
    pats = "overthecap.com/salary-cap/new-england-patriots"
    cdx = [["urlkey", "timestamp", "original", "mimetype", "statuscode"]] + [
        ["k", ts, pats, "text/html", "200"]
        for ts in ("20261001120000", "20261108120000", "20261113120000")
    ]
    before = gzip.compress(team_page(_roster(44) + [("Gone Guy", 321, "$4,400,000")]).encode())
    after = team_page(_roster(44)).encode()
    calls = []

    def get(url):
        calls.append(url)
        if "/cdx/" in url:
            return json.dumps(cdx).encode()
        if "20261113120000" in url:
            return after
        if "20261108120000" in url:
            return before
        return after

    doc = {"archived": [], "archive_tried": {}}
    unpriced = [
        {"team": "NE", "gsis_id": "00-GONE", "name": "Gone Guy", "last_week": 9, "apy": 4_000_000},
        {
            "team": "NE",
            "gsis_id": "00-NOPE",
            "name": "Never Listed",
            "last_week": 9,
            "apy": 2_000_000,
        },
    ]
    found = otc.archive_backfill(
        doc,
        unpriced,
        _games(),
        TEAMS,
        contracts_df,
        2026,
        get=get,
        today=date(2026, 11, 30),
        pause=0,
    )
    assert [(r["player"], r["cap_number"]) for r in found] == [("Gone Guy", 4_400_000)]
    assert "20261108120000" in found[0]["source"]
    # The copy from after his release (Nov 13, past week 10's first game) is never read.
    assert not any("20261113120000" in c for c in calls)
    assert doc["archive_tried"] == {"NE|00-NOPE": "2026-11-30"}

    # A player not found waits ARCHIVE_RETRY_DAYS before the next try; one found is done.
    again = otc.archive_backfill(
        doc,
        unpriced,
        _games(),
        TEAMS,
        contracts_df,
        2026,
        get=get,
        today=date(2026, 12, 2),
        pause=0,
    )
    assert again == []


def test_archived_rows_price_a_departed_player(contracts_df):
    status = pl.DataFrame(
        [
            {
                "week": 1,
                "team": "PIT",
                "gsis_id": "00-VQB",
                "player_name": "Veteran Qb",
                "roster_status": "ACT",
            },
            {
                "week": 12,
                "team": "PIT",
                "gsis_id": "00-VQB",
                "player_name": "Veteran Qb",
                "roster_status": "CUT",
            },
        ],
        schema_overrides={"week": pl.Int32},
    )
    cy = contracts.contract_years(
        contracts_df, 2026, {"Patriots": "NE", "Steelers": "PIT"}
    ).with_columns(
        pl.lit(False).alias("departed"), pl.lit(None, dtype=pl.String).alias("departed_from")
    )
    archived = pl.DataFrame(
        [
            {
                "team": "PIT",
                "gsis_id": "00-VQB",
                "player": "Veteran Qb",
                "cap_number": 7_000_000,
                "source": "s",
                "checked": "d",
            }
        ]
    )
    rows, unpriced = departed.departed_rows(
        contracts_df, cy, status, 2026, 12, {"Patriots": "NE", "Steelers": "PIT"}, archived=archived
    )
    assert unpriced == []
    row = rows.row(0, named=True)
    assert (row["cap_number"], row["departed_from"]) == (7_000_000, "archive")


def _health(otc_status):
    return health.evaluate(
        week=12,
        freshness={"roster_week": 12, "injury_week": 12},
        reconcile_report=None,
        totals={},
        previous=None,
        otc_status=otc_status,
    )


def test_health_flags_a_stale_or_missing_overthecap_read():
    assert _health({"read": True, "age_hours": 5, "errors": []}) == []
    notice = _health({"read": True, "age_hours": 5, "errors": ["PIT: timed out"]})
    assert [i.level for i in notice] == ["notice"]
    stale = _health({"read": True, "age_hours": 50, "errors": []})
    assert [(i.level, i.title) for i in stale] == [("warning", "OverTheCap pages are stale")]
    assert _health({"read": True, "age_hours": 120, "errors": []})[0].level == "error"
    assert _health({"read": False, "age_hours": None})[0].title == "OverTheCap pages not read"
    off = _health({"enabled": False, "read": False, "age_hours": None})
    assert [(i.level, i.title) for i in off] == [("notice", "OverTheCap read is off")]


def test_player_page_season_history():
    page = (
        "<html><body><div id='contract-history'><h4>Season History</h4>"
        "<table class='contract salary-cap-history player-new'>"
        "<tr><th>Year</th><th>Team</th><th>Base Salary</th><th>CapNumber</th><th>Cap %</th></tr>"
        "<tr><td>2025</td><td>Saints</td><td>$1,500,000</td><td>$3,800,000</td><td>1.3%</td></tr>"
        "<tr><td>2026</td><td>Saints</td><td>$9,000,000</td><td>$11,300,000</td><td>3.7%</td></tr>"
        "<tr><td>Total</td><td>$1</td><td>$2</td><td>$3</td><td></td></tr>"
        "</table></div></body></html>"
    )
    assert otc.parse_player_seasons(page) == [
        {"year": 2025, "team": "Saints", "cap_number": 3_800_000},
        {"year": 2026, "team": "Saints", "cap_number": 11_300_000},
    ]
