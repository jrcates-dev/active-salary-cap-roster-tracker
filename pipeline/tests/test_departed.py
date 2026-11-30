import json

import polars as pl

from captracker import contracts, departed

TEAMS = {"Patriots": "NE", "Packers": "GB", "Bengals": "CIN", "Steelers": "PIT"}


def _status(rows):
    return pl.DataFrame(
        [
            {"week": w, "team": t, "gsis_id": g, "player_name": n, "roster_status": s}
            for w, t, g, n, s in rows
        ],
        schema_overrides={"week": pl.Int32},
    )


def _contract_rows(contracts_df):
    cy = contracts.contract_years(contracts_df, 2026, TEAMS)
    return cy.with_columns(
        pl.lit(False).alias("departed"), pl.lit(None, dtype=pl.String).alias("departed_from")
    )


def _cut_veteran(apy=22.5):
    """A one-year deal signed this season, marked inactive after his release: OverTheCap
    keeps no priced season for it."""
    return {
        "player": "Veteran Qb",
        "position": "QB",
        "team": "Steelers",
        "is_active": False,
        "year_signed": 2026,
        "years": 1,
        "value": apy,
        "apy": apy,
        "guaranteed": 10.0,
        "apy_cap_pct": 0.08,
        "gsis_id": "00-VQB",
        "otc_id": 99,
        "player_page": "x",
        "season_history": [],
    }


def _file(contracts_df, *extra):
    rows = contracts_df.to_dicts() + list(extra)
    return pl.DataFrame(rows, schema=contracts_df.schema)


def test_cut_player_keeps_his_row_for_the_weeks_he_was_there(contracts_df):
    status = _status(
        [
            (1, "PIT", "00-VQB", "Veteran Qb", "ACT"),
            (11, "PIT", "00-VQB", "Veteran Qb", "ACT"),
            (12, "PIT", "00-VQB", "Veteran Qb", "CUT"),
        ]
    )
    rows, unpriced = departed.departed_rows(
        _file(contracts_df, _cut_veteran()), _contract_rows(contracts_df), status, 2026, 12, TEAMS
    )
    assert unpriced == []
    row = rows.row(0, named=True)
    assert (row["team"], row["gsis_id"], row["cap_number"]) == ("PIT", "00-VQB", 22_500_000)
    assert row["departed"] and row["departed_from"] == "derived"


def test_memory_beats_a_derived_figure_and_hand_beats_memory(contracts_df, tmp_path):
    status = _status([(1, "PIT", "00-VQB", "Veteran Qb", "ACT")])
    remembered = (
        _contract_rows(contracts_df)
        .head(1)
        .with_columns(
            pl.lit("PIT").alias("team"),
            pl.lit("00-VQB").alias("gsis_id"),
            pl.lit(18_000_000, dtype=pl.Int64).alias("cap_number"),
        )
    )
    path = tmp_path / "cap_memory.json"
    departed.write_memory(path, None, remembered, 2026)
    memory = departed.read_memory(path, 2026)
    file = _file(contracts_df, _cut_veteran())
    rows, _ = departed.departed_rows(
        file, _contract_rows(contracts_df), status, 2026, 2, TEAMS, memory=memory
    )
    assert rows["cap_number"].to_list() == [18_000_000]
    assert rows["departed_from"].to_list() == ["memory"]

    hand = pl.DataFrame(
        {
            "team": ["PIT"],
            "gsis_id": ["00-VQB"],
            "player": ["Veteran Qb"],
            "cap_number": [21_000_000],
        }
    )
    rows, _ = departed.departed_rows(
        file, _contract_rows(contracts_df), status, 2026, 2, TEAMS, memory=memory, hand=hand
    )
    assert rows["cap_number"].to_list() == [21_000_000]
    assert rows["departed_from"].to_list() == ["hand"]


def test_memory_keeps_rows_the_files_dropped(contracts_df, tmp_path):
    path = tmp_path / "cap_memory.json"
    cy = _contract_rows(contracts_df)
    departed.write_memory(path, None, cy, 2026)
    first = departed.read_memory(path, 2026)
    # Next run: the QB's deal is gone from the file; his remembered row stays.
    departed.write_memory(path, first, cy.filter(pl.col("gsis_id") != "00-QB"), 2026)
    doc = json.loads(path.read_text())
    assert {r["gsis_id"] for r in doc["rows"]} == set(cy["gsis_id"].drop_nulls().to_list())
    assert departed.read_memory(path, 2025) is None


def test_traded_player_is_priced_back_from_his_new_teams_share(contracts_df):
    # The QB (a $40M cap number at NE in the fixture) is traded to GB in week 10: the
    # file now holds only GB's share of the season, 9/18 of his salary.
    cy = _contract_rows(contracts_df).with_columns(
        pl.when(pl.col("gsis_id") == "00-QB").then(pl.lit("GB")).otherwise("team").alias("team"),
        pl.when(pl.col("gsis_id") == "00-QB")
        .then(pl.lit(15_000_000, dtype=pl.Int64))
        .otherwise("cap_number")
        .alias("cap_number"),
        pl.when(pl.col("gsis_id") == "00-QB")
        .then(pl.lit(0, dtype=pl.Int64))
        .otherwise("prorated_bonus")
        .alias("prorated_bonus"),
    )
    status = _status(
        [
            (9, "NE", "00-QB", "Star QB", "ACT"),
            (10, "GB", "00-QB", "Star QB", "ACT"),
        ]
    )
    rows, unpriced = departed.departed_rows(contracts_df, cy, status, 2026, 10, TEAMS)
    assert unpriced == []
    row = rows.row(0, named=True)
    assert (row["team"], row["cap_number"], row["departed_from"]) == (
        "NE",
        30_000_000,
        "trade_estimate",
    )


def test_unpriced_departure_is_listed(contracts_df):
    gone = {
        **_cut_veteran(10.5),
        "year_signed": 2025,
        "years": 3,
        "season_history": [],
    }
    status = _status(
        [
            (5, "PIT", "00-VQB", "Veteran Qb", "ACT"),
            (6, "PIT", "00-VQB", "Veteran Qb", "CUT"),
        ]
    )
    rows, unpriced = departed.departed_rows(
        _file(contracts_df, gone), _contract_rows(contracts_df), status, 2026, 6, TEAMS
    )
    assert rows.is_empty()
    assert unpriced == [
        {
            "team": "PIT",
            "gsis_id": "00-VQB",
            "name": "Veteran Qb",
            "last_week": 5,
            "apy": 10_500_000,
        }
    ]


def _fact(name, cap, bonus=0):
    return pl.DataFrame(
        {
            "team": ["PIT"],
            "gsis_id": ["00-X"],
            "name": [name],
            "player_name": [name],
            "contract_position": ["QB"],
            "players_position": ["QB"],
            "contract_cap_number": [cap],
            "prorated_bonus": [bonus],
            "cap_source": ["contract"],
        }
    )


def _roster(years_exp):
    return pl.DataFrame({"week": [1], "gsis_id": ["00-X"], "years_exp": [years_exp]})


def test_provisional_dead_for_a_vested_veteran_is_his_season():
    status = _status([(w, "PIT", "00-X", "Veteran", "ACT") for w in range(1, 12)])
    status = pl.concat([status, _status([(12, "PIT", "00-X", "Veteran", "CUT")])])
    out = departed.provisional_dead(_fact("Veteran", 22_500_000), status, _roster(20), 12, 11, [])
    assert out == [
        {
            "team": "PIT",
            "name": "Veteran",
            "pos": "QB",
            "amount": 22_500_000,
            "estimated": True,
            "released_week": 12,
        }
    ]
    # Already in OverTheCap's table (names matched loosely): no estimate.
    listed = [{"team": "PIT", "name": "Veteran Jr.", "pos": "QB", "amount": 1}]
    assert (
        departed.provisional_dead(_fact("Veteran", 22_500_000), status, _roster(20), 12, 11, listed)
        == []
    )
    # Released before the reference week: OverTheCap's total already has him.
    assert (
        departed.provisional_dead(_fact("Veteran", 22_500_000), status, _roster(20), 12, 12, [])
        == []
    )


def test_provisional_dead_for_a_young_player_is_bonus_plus_salary_paid():
    status = _status([(w, "PIT", "00-X", "Young", "ACT") for w in range(1, 10)])
    status = pl.concat([status, _status([(10, "PIT", "00-X", "Young", "CUT")])])
    out = departed.provisional_dead(
        _fact("Young", 1_900_000, bonus=100_000), status, _roster(2), 10, 9, []
    )
    # $100K bonus + 9 of 18 weeks of $1.8M salary.
    assert out[0]["amount"] == 1_000_000
