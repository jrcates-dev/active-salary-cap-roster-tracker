import polars as pl

from captracker.export import week_group_money
from captracker.results import team_results


def _stats_row(team, opp, **kw):
    base = {
        "season": 2026,
        "season_type": "REG",
        "week": 3,
        "game_id": "2026_03_LA_SEA",
        "team": team,
        "opponent_team": opp,
        "attempts": 30,
        "sacks_suffered": 2,
        "carries": 25,
        "rushing_yards": 100,
        "targets": 29,
        "receiving_yards": 210,
        "passing_epa": 1.234,
        "def_qb_hits": 5,
    }
    return {**base, **kw}


def test_team_results_pairs_each_offense_with_the_defense_hits():
    stats = pl.DataFrame(
        [
            _stats_row("LA", "SEA", def_qb_hits=7),
            _stats_row("SEA", "LA", sacks_suffered=4, def_qb_hits=3),
            _stats_row("SEA", "LA", season_type="POST", game_id="2026_19_LA_SEA"),
        ]
    )
    rows = {r["team"]: r for r in team_results(stats, 2026)}
    assert set(rows) == {"LA", "SEA"}
    # LA's passer was hit by SEA's defense: SEA's def_qb_hits.
    assert rows["LA"]["qb_hits"] == 3
    assert rows["SEA"]["qb_hits"] == 7
    assert rows["SEA"]["dropbacks"] == 34
    assert rows["SEA"]["sacks"] == 4
    assert rows["LA"]["pass_epa"] == 1.23


def test_team_results_empty():
    assert team_results(pl.DataFrame(), 2026) == []


def test_week_group_money_splits_starters_field_and_total():
    players = pl.DataFrame(
        {
            "week": [4] * 5,
            "team": ["KC"] * 5,
            "group": ["OL", "OL", "OL", "OL", None],
            "cap": [10, 20, 40, 80, 160],
            "flag": ["active", "questionable", "inactive", "unknown", "active"],
            "starter": [True, None, True, False, True],
        }
    )
    [row] = week_group_money(players)
    # The active starter, plus the questionable backup in the out starter's place.
    assert row == {"week": 4, "team": "KC", "group": "OL", "starters": 30, "field": 30, "total": 70}


def test_week_group_money_puts_the_next_man_up_in_an_out_starters_place():
    players = pl.DataFrame(
        {
            "week": [5] * 4,
            "team": ["NYJ"] * 4,
            "group": ["QB"] * 4,
            "cap": [40_000_000, 3_000_000, 1_000_000, 2_000_000],
            "flag": ["inactive", "active", "active", "inactive"],
            "starter": [True, False, False, False],
        }
    )
    [row] = week_group_money(players)
    # The starter is out; the best-paid backup on the field takes his place.
    assert row["starters"] == 3_000_000
    assert row["field"] == 4_000_000
