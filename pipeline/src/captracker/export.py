"""Export a compact JSON snapshot for the web app.

The site reads one file per build: `web/data/snapshot.json`. The real snapshot is
gitignored so it never enters the repository's history; the daily job builds it and
bakes it into the published static site. CI and fresh clones build against a
synthetic fixture (`web/data/fixture.json`) that `export --fixture` generates.
"""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl

from . import contract_detail, contracts
from .positions import POSITION_GROUPS

ROLLUP_FIELDS = [
    "team",
    "level",
    "unit",
    "position_group",
    "cap_total",
    "players",
    "cap_active",
    "cap_inactive",
    "cap_questionable",
    "cap_unknown",
    "cap_inactive_week",
    "cap_inactive_season",
    "cap_inactive_year",
]


def _records(df: pl.DataFrame) -> list[dict]:
    return df.to_dicts()


def _games(games: pl.DataFrame, season: int) -> list[dict]:
    """Every regular-season game, so the site can show any week's slate and preview
    future matchups with the current rosters."""
    g = games.filter((pl.col("season") == season) & (pl.col("game_type") == "REG"))
    return _records(
        g.select(
            "game_id",
            "week",
            "gameday",
            "gametime",
            "away_team",
            "home_team",
            "away_score",
            "home_score",
        ).sort(["week", "gameday", "gametime"])
    )


# What the site shows for a player in an earlier week: who he is, his cap number and
# why he was out. Contract terms and headshots come from the current week's rows; the
# birth date rides along so a player since released still shows his age.
HISTORY_PLAYER_FIELDS = [
    "week",
    "team",
    "key",
    "name",
    "birth_date",
    "pos",
    "group",
    "unit",
    "cap",
    "flag",
    "reason",
    "absence",
    "outlook_basis",
    "outlook_note",
    "report_status",
    "injury",
    "starter",
    "depth_role",
]


def _with_outlook(fact: pl.DataFrame, season: int, outlook: pl.DataFrame | None) -> pl.DataFrame:
    """Attach what each player is paid from here on (`contracts.contract_outlook`).

    A contract with no year-by-year breakdown (a 2026 rookie, cap derived from the
    wage scale) falls back to its APY, which is the per-year figure of a brand-new
    deal; `per_year_basis` says which. Estimated minimum rows and practice squad
    players (paid practice squad wages, not their contract) get none.
    """
    if outlook is None:
        outlook = pl.DataFrame(schema=contracts.OUTLOOK_SCHEMA)
    df = fact.join(outlook, on=["otc_id", "team"], how="left")
    contract_row = pl.col("cap_source").is_in(["contract", "derived_rookie_scale"]) & (
        pl.col("roster_status").fill_null("") != "DEV"
    )
    fallback = pl.col("per_year").is_null() & pl.col("contract_apy").is_not_null()
    return df.with_columns(
        pl.when(~contract_row)
        .then(None)
        .when(fallback)
        .then(pl.lit("apy"))
        .when(pl.col("per_year").is_not_null())
        .then(pl.lit("cash"))
        .alias("per_year_basis"),
        pl.when(contract_row).then(pl.coalesce("per_year", "contract_apy")).alias("per_year"),
        pl.when(~contract_row)
        .then(None)
        .when(fallback & pl.col("year_signed").is_not_null())
        .then(
            (pl.col("year_signed") + pl.col("contract_years").fill_null(1) - 1)
            .clip(lower_bound=season)
            .cast(pl.Int32)
        )
        .otherwise(pl.col("deal_thru"))
        .alias("deal_thru"),
        *[pl.when(contract_row).then(pl.col(c)).alias(c) for c in ("gtd_thru", "dead_if_cut")],
        pl.when(contract_row).then(pl.col("money_years")).alias("money_years"),
    )


def player_records(
    fact: pl.DataFrame,
    season: int,
    depth_roles: pl.DataFrame | None = None,
    outlook: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One row per player counting against a team's cap, in the shape the site reads.

    `depth_roles` (`depth.week_roles`) adds starter and depth_role; without it they are
    left blank. `outlook` (`contracts.contract_outlook`) adds the per-year average and
    guarantee years; without it every contract falls back to APY.
    """
    fact = _with_outlook(fact.filter(pl.col("counts_against_cap")), season, outlook)
    if depth_roles is not None:
        fact = fact.join(depth_roles, on=["team", "gsis_id"], how="left")
    else:
        fact = fact.with_columns(
            pl.lit(None, dtype=pl.Boolean).alias("starter"),
            pl.lit(None, dtype=pl.String).alias("depth_role"),
        )
    return (
        fact.with_columns(
            pl.when(pl.col("year_signed").is_not_null() & pl.col("contract_years").is_not_null())
            .then(pl.col("year_signed") + pl.col("contract_years") - season)
            .otherwise(None)
            .alias("years_left")
        )
        .select(
            "week",
            "team",
            pl.col("player_key").alias("key"),
            pl.coalesce("name", "player_name").alias("name"),
            # From the nflverse players file; the site works out his age from it.
            pl.col("birth_date").cast(pl.String),
            pl.coalesce("contract_position", "players_position").alias("pos"),
            pl.col("position_group").alias("group"),
            "unit",
            pl.col("cap_number").alias("cap"),
            pl.col("contract_cap_number").alias("contract_cap"),
            pl.col("cap_source").alias("source"),
            pl.col("gameday_flag").alias("flag"),
            pl.col("inactive_reason").alias("reason"),
            # "gameday" when a posted gameday list (ESPN, unofficial) settled the flag.
            pl.col("flag_source").alias("flag_source"),
            "absence",
            "outlook_basis",
            "outlook_note",
            "roster_status",
            "report_status",
            "injury",
            "years_left",
            "contract_apy",
            "per_year",
            "per_year_basis",
            "deal_thru",
            "gtd_thru",
            "dead_if_cut",
            "money_years",
            "year_signed",
            "contract_years",
            "contract_value",
            "contract_guaranteed",
            "headshot",
            "starter",
            "depth_role",
        )
        .sort(["team", "cap"], descending=[False, True])
    )


def week_out_players(
    fact: pl.DataFrame, season: int, depth_roles: pl.DataFrame | None = None
) -> list[dict]:
    """The players behind one week's money out: everyone out or questionable that week.

    These are the rows the "Money out by week" chart sums, so a week's bar on the
    site always matches the list it opens.
    """
    rows = player_records(fact, season, depth_roles).filter(
        pl.col("flag").is_in(["inactive", "questionable"])
    )
    return _records(rows.select(HISTORY_PLAYER_FIELDS))


def week_group_money(players: pl.DataFrame) -> list[dict]:
    """Each team's money per position group in one week, in the three views a matchup
    compares: the depth chart's starters on the field, everyone on the field (active plus
    questionable), and everyone but the practice squad.

    A starter who is out gives his place to the next man up, the group's best-paid player
    on the field who is not a starter, as the site's starters view does
    (`starterMoney` in web/src/lib/matchup.ts). `players` is `player_records` for that
    week. The site ranks earlier games' edges from these, so a week-9 game is judged on
    week-9 rosters and statuses.
    """
    keys = ["week", "team", "group"]
    p = players.filter(pl.col("group").is_not_null()).with_columns(
        pl.col("flag").is_in(["active", "questionable"]).alias("on_field"),
        pl.col("starter").fill_null(False).alias("starter"),
    )
    starters = p.filter(pl.col("starter") & (pl.col("flag") != "unknown"))
    open_places = starters.group_by(keys).agg(
        pl.col("on_field").not_().sum().alias("open"),
        pl.when(pl.col("on_field")).then(pl.col("cap")).otherwise(0).sum().alias("starters"),
    )
    bench = (
        p.filter(~pl.col("starter") & pl.col("on_field"))
        .sort("cap", descending=True)
        .with_columns(pl.int_range(pl.len()).over(keys).alias("depth"))
        .join(open_places.select(*keys, "open"), on=keys, how="inner")
        .filter(pl.col("depth") < pl.col("open"))
        .group_by(keys)
        .agg(pl.col("cap").sum().alias("next_up"))
    )
    money = p.group_by(keys).agg(
        pl.when(pl.col("on_field")).then(pl.col("cap")).otherwise(0).sum().alias("field"),
        pl.when(pl.col("flag") != "unknown").then(pl.col("cap")).otherwise(0).sum().alias("total"),
    )
    return _records(
        money.join(open_places.select(*keys, "starters"), on=keys, how="left")
        .join(bench, on=keys, how="left")
        .select(
            *keys,
            (pl.col("starters").fill_null(0) + pl.col("next_up").fill_null(0)).alias("starters"),
            "field",
            "total",
        )
        .sort(keys)
    )


def with_estimated_dead(charges: list[dict], estimated: list[dict]) -> list[dict]:
    """OverTheCap's dead money charges plus the pipeline's estimates for players released
    since it was read (`departed.provisional_dead`), largest first within a team."""
    out = [{**c, "estimated": False} for c in charges] + list(estimated)
    return sorted(out, key=lambda c: (c["team"], -c["amount"]))


def add_estimated_dead(team_summary: pl.DataFrame, estimated: list[dict]) -> pl.DataFrame:
    """Each team's dead money plus its estimated charges, and the estimate on its own
    (`dead_estimated`) so the site can say how much of the total is estimated."""
    by_team: dict[str, int] = {}
    for c in estimated:
        by_team[c["team"]] = by_team.get(c["team"], 0) + int(c["amount"])
    extra = pl.DataFrame(
        {"team": list(by_team), "dead_estimated": list(by_team.values())},
        schema={"team": pl.String, "dead_estimated": pl.Int64},
    )
    out = team_summary.join(extra, on="team", how="left").with_columns(
        pl.col("dead_estimated").fill_null(0)
    )
    if "dead_money" in out.columns:
        out = out.with_columns(
            pl.when(pl.col("dead_money").is_not_null())
            .then(pl.col("dead_money") + pl.col("dead_estimated"))
            .alias("dead_money")
        )
    return out


def build_export(
    *,
    season: int,
    week: int,
    teams: pl.DataFrame,
    team_summary: pl.DataFrame,
    rollup: pl.DataFrame,
    fact: pl.DataFrame,
    games: pl.DataFrame,
    reconcile_report: dict | None,
    freshness: dict | None = None,
    history: list[dict] | None = None,
    history_players: list[dict] | None = None,
    history_groups: list[dict] | None = None,
    results: list[dict] | None = None,
    depth_roles: pl.DataFrame | None = None,
    dead_charges: list[dict] | None = None,
    outlook: pl.DataFrame | None = None,
    contracts: list[dict] | None = None,
    gameday: dict | None = None,
) -> dict:
    players = player_records(fact, season, depth_roles, outlook)
    return {
        "season": season,
        "week": week,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "fixture": False,
        "groups": [
            {"code": g.code, "label": g.label, "unit": g.unit, "order": g.order}
            for g in POSITION_GROUPS
        ],
        "teams": _records(teams),
        "summary": _records(team_summary.drop("season", "week")),
        "rollup": _records(rollup.select(ROLLUP_FIELDS)),
        "players": _records(players.drop("week")),
        "games": _games(games, season),
        "reconcile": reconcile_report,
        "freshness": freshness,
        "history": history or [],
        "history_players": history_players or [],
        # Earlier weeks' money per team and position group, for those games' edges.
        "history_groups": history_groups or [],
        # What each offense did in each finished game (`results.team_results`).
        "results": results or [],
        "dead_charges": dead_charges or [],
        "contracts": contracts or [],
        # Which games' gameday inactive lists are in (`gameday.site_summary`), or None.
        "gameday": gameday,
    }


def write_export(data: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":"), default=str))
    return path


def build_fixture(real: dict, seed: int = 7) -> dict:
    """A synthetic snapshot with the real structure and no real player data.

    Team names and colors are kept (public reference data); every player is renamed
    and every dollar figure is replaced, so the fixture can live in a public repo.
    """
    rng = random.Random(seed)
    # Birth dates draw from their own stream, so adding them left every other value alone.
    births = random.Random(seed + 1)
    kickoff = date(real["season"], 9, 1)
    flags = ["active"] * 14 + ["inactive"] * 3 + ["questionable"] * 2 + ["unknown"]
    reasons = {"inactive": ["injured_reserve", "injured_reserve", "out", "inactive_list"]}
    absence_of = {"out": "week", "inactive_list": "week"}
    weights = {
        "QB": 3, "RB": 4, "WR": 6, "TE": 3, "OL": 9, "IDL": 6, "EDGE": 5,
        "LB": 5, "CB": 6, "S": 4, "K": 1, "P": 1, "LS": 1,
    }  # fmt: skip
    # The first n of each group start: 11 on offense, a base defense plus the nickel.
    starters = {
        "QB": 1, "RB": 1, "WR": 3, "TE": 1, "OL": 5, "IDL": 2, "EDGE": 2,
        "LB": 3, "CB": 3, "S": 2, "K": 1, "P": 1, "LS": 1,
    }  # fmt: skip
    group_unit = {g["code"]: g["unit"] for g in real["groups"]}
    players: list[dict] = []
    for t in real["teams"]:
        abbr = t["team"]
        for code, n in weights.items():
            for i in range(n):
                cap = int(rng.lognormvariate(14.2 if i else 15.6, 0.9))
                cap = max(247_500, min(cap, 55_000_000)) // 500 * 500
                flag = rng.choice(flags)
                reason = rng.choice(reasons.get(flag, [None]))
                # Reserve list: about a third of them done for the year.
                absence = absence_of.get(reason, "season") if reason else None
                if absence == "season" and rng.random() < 0.35:
                    absence = "year"
                basis = (
                    ("table" if absence == "year" else rng.choice([None, "designated_for_return"]))
                    if absence in ("season", "year")
                    else None
                )
                years_left = rng.randint(0, 4)
                outlook = _fixture_outlook(cap, real["season"], years_left, rng)
                players.append(
                    {
                        "team": abbr,
                        "key": f"{abbr}-{code}-{i}",
                        "name": f"{abbr} {code} {i + 1}",
                        # 21 to 36 at kickoff, most in their mid-twenties, like a real roster.
                        "birth_date": (
                            kickoff - timedelta(days=int(births.triangular(21, 36, 25) * 365.25))
                        ).isoformat(),
                        "pos": code,
                        "group": code,
                        "unit": group_unit[code],
                        "cap": cap,
                        "contract_cap": cap,
                        "source": "contract",
                        "flag": flag,
                        "reason": reason,
                        "absence": absence,
                        "outlook_basis": basis,
                        "outlook_note": "Season-ending injury (synthetic)"
                        if basis == "table"
                        else None,
                        "roster_status": "ACT",
                        "report_status": None,
                        "injury": None,
                        "years_left": years_left,
                        "contract_apy": cap,
                        **outlook,
                        "headshot": None,
                        "starter": i < starters[code],
                        "depth_role": f"{code}{i + 1}",
                    }
                )
    pdf = pl.DataFrame(players)
    flag_cols = [
        pl.when(pl.col("flag") == f).then(pl.col("cap")).otherwise(0).sum().alias(f"cap_{f}")
        for f in ("active", "inactive", "questionable", "unknown")
    ]
    absence_cols = [
        pl.when((pl.col("flag") == "inactive") & (pl.col("absence") == a))
        .then(pl.col("cap"))
        .otherwise(0)
        .sum()
        .alias(f"cap_inactive_{a}")
        for a in ("week", "season", "year")
    ]
    aggs = [
        pl.col("cap").sum().alias("cap_total"),
        pl.len().alias("players"),
        *flag_cols,
        *absence_cols,
    ]
    by_group = pdf.group_by("team", "unit", "group").agg(aggs).rename({"group": "position_group"})
    by_unit = (
        pdf.group_by("team", "unit").agg(aggs).with_columns(pl.lit("all").alias("position_group"))
    )
    by_team = (
        pdf.group_by("team")
        .agg(aggs)
        .with_columns(pl.lit("all").alias("unit"), pl.lit("all").alias("position_group"))
    )
    cols = ROLLUP_FIELDS[:1] + ROLLUP_FIELDS[2:]
    rollup = pl.concat(
        [
            by_team.select(cols).with_columns(pl.lit("team").alias("level")),
            by_unit.select(cols).with_columns(pl.lit("unit").alias("level")),
            by_group.select(cols).with_columns(pl.lit("group").alias("level")),
        ]
    ).select(ROLLUP_FIELDS)
    summary = by_team.select(
        "team", "cap_total", "players", "cap_active", "cap_inactive", "cap_questionable",
        "cap_unknown", "cap_inactive_week", "cap_inactive_season", "cap_inactive_year",
    ).with_columns(
        pl.lit(0).alias("players_estimated"),
        pl.lit(0).alias("cap_estimated"),
        pl.lit(0).alias("players_rookie_derived"),
        pl.lit(0).alias("cap_rookie_derived"),
        pl.lit(0).alias("cap_off_roster"),
        pl.lit(real["week"]).alias("status_week"),
        pl.lit(False).alias("on_bye"),
        pl.lit("injury_report").alias("status_source"),
        pl.lit(20_000_000).alias("dead_money"),
        pl.lit(10_000_000).alias("cap_space"),
        pl.lit(None, dtype=pl.Int64).alias("ref_active_cap"),
        pl.lit("fixture").alias("reference_as_of"),
    ).with_columns(
        (pl.col("cap_total") + pl.col("dead_money") + pl.col("cap_space")).alias("adjusted_cap")
    )  # fmt: skip
    history, history_players, history_groups = _fixture_history(players, real["week"], rng)
    return {
        **real,
        "generated_at": "fixture",
        "fixture": True,
        "summary": _records(summary.sort("team")),
        "rollup": _records(rollup),
        "players": players,
        "reconcile": None,
        "history": history,
        "history_players": history_players,
        "history_groups": history_groups,
        "dead_charges": _fixture_dead_charges(real["teams"], 20_000_000, rng),
        "contracts": [_fixture_contract(p, real["season"], rng) for p in players],
    }


def _fixture_outlook(cap: int, season: int, years_left: int, rng: random.Random) -> dict:
    """Synthetic forward money: cash near the cap number, a raise most years, the
    first few seasons guaranteed, sometimes a signing bonus that pushes the cap
    number below this year's cash, and sometimes void years at the end."""
    seasons = list(range(season, season + max(years_left, 1)))
    bonus = rng.random() < 0.35 and cap > 3_000_000
    cash_now = int(cap * (rng.uniform(1.6, 3.2) if bonus else rng.uniform(0.9, 1.1)))
    rows = []
    for i, y in enumerate(seasons):
        cash = cash_now if i == 0 else int(cap * rng.uniform(0.9, 1.4))
        rows.append(
            {
                "season": y,
                "cap": cap if i == 0 else int(cash * rng.uniform(1.0, 1.2)),
                "cash": cash // 1000 * 1000,
                "gtd": i == 0 or (i <= 1 and rng.random() < 0.6),
                "kind": "counted",
            }
        )
    voids = rng.randint(1, 2) if bonus else 0
    for j in range(voids):
        rows.append(
            {
                "season": seasons[-1] + 1 + j,
                "cap": int(cap * 0.3) if j == 0 else 0,
                "cash": 0,
                "gtd": False,
                "kind": "void",
            }
        )
    counted = [r for r in rows if r["kind"] == "counted"]
    gtd_future = [r["season"] for r in counted if r["season"] > season and r["gtd"]]
    future = [r for r in rows if r["season"] > season]
    value = sum(r["cash"] for r in counted)
    return {
        "per_year": round(value / len(counted)),
        "per_year_basis": "cash",
        "deal_thru": seasons[-1],
        "gtd_thru": max(gtd_future) if gtd_future else None,
        "dead_if_cut": sum(r["cap"] - r["cash"] for r in future if r["kind"] == "void")
        + sum(r["cash"] for r in future if r["gtd"]),
        "money_years": rows,
        "year_signed": season - rng.randint(0, 2),
        "contract_years": len(seasons) + rng.randint(0, 2),
        "contract_value": value,
        "contract_guaranteed": sum(r["cash"] for r in counted if r["gtd"]),
    }


def _fixture_contract(p: dict, season: int, rng: random.Random) -> dict:
    """A synthetic contract record for a fixture player, in the shape
    `contract_detail.contract_details` writes, run through the same ledger rules.

    His deal's seasons follow `money_years`; the signing bonus, when there is one, is
    paid in the signing year and spread over five seasons at most (void years at the
    end carry the rest), and this season's cap number is his fixture cap.
    """
    years = [y for y in p["money_years"] if y["kind"] != "void"]
    voids = [y for y in p["money_years"] if y["kind"] == "void"]
    signed = p["year_signed"]
    first, last = signed, years[-1]["season"]
    span = last - first + 1 + len(voids)
    bonus = (
        rng.randrange(2_000_000, 40_000_000, 50_000)
        if p["cap"] > 6_000_000 and rng.random() < 0.6
        else 0
    )
    n = min(contract_detail.MAX_PRORATION_YEARS, span)
    per = bonus // n if bonus else 0
    cash_by = {y["season"]: y["cash"] for y in years}
    gtd_by = {y["season"]: y["gtd"] for y in years}
    nick = {p["team"]: p["team"]}
    by: dict[int, dict] = {}
    for y in range(first, last + 1 + len(voids)):
        prorated = per if y < first + n else 0
        void = y > last
        workout = 0 if void or rng.random() < 0.6 else 250_000
        if y == season:
            base = max(p["cap"] - prorated - workout, 0)
        elif void:
            base = 0
        else:
            target = cash_by.get(y) or int(p["cap"] * rng.uniform(0.85, 1.15))
            base = max(target - workout, 0)
        cash = 0 if void else base + workout + (bonus if y == signed else 0)
        cap = base + prorated + workout
        if void and y == last + 1:
            # The first void year carries the proration still to come.
            cap = sum(per for z in range(y, first + n))
        by[y] = {
            "base_salary": base,
            "prorated_bonus": prorated,
            "option_bonus": 0,
            "roster_bonus": 0,
            "workout_bonus": workout,
            "per_game_roster_bonus": 0,
            "other_bonus": 0,
            "guaranteed_salary": base if (y <= season or gtd_by.get(y)) and not void else 0,
            "cash_paid": cash,
            "cap_number": cap,
            "cap_percent": round(cap / 301_200_000, 4) if y <= season else None,
            "team": p["team"],
        }
    rows = contract_detail.season_rows(by, first, season, nick)
    value = sum(r["cash"] for r in rows if r["kind"] != "void")
    release = (
        contract_detail.release_costs(by, season + 1)
        if any(r["season"] == season + 1 and r["kind"] in ("counted", "token") for r in rows)
        else None
    )
    deal = {
        "type": rng.choice(["Drafted", "UFA", "Extension", "SFA"]),
        "team": p["team"],
        "signed": signed,
        "years": last - first + 1,
        "value": value,
        "apy": round(value / (last - first + 1)),
        "apy_cap_pct": round(value / (last - first + 1) / 301_200_000, 3),
        "guaranteed": bonus + sum(r["gtd"] for r in rows if r["kind"] != "void"),
        "signing_bonus": contract_detail.signing_bonus(by, signed),
        "last_season": last,
        "earned": sum(r["cash"] for r in rows if r["season"] < season),
        "pct_earned": None,
    }
    history = [
        {
            "team": deal["team"],
            "type": deal["type"],
            "status": "Active",
            "signed": signed,
            "years": deal["years"],
            "value": value,
            "apy": deal["apy"],
            "guaranteed": deal["guaranteed"],
            "earned": deal["earned"],
            "pct_earned": round(deal["earned"] / value, 3) if value else None,
        }
    ]
    if signed > season - 3:
        old = rng.randrange(800_000, 20_000_000, 10_000) * 4
        history.append(
            {
                "team": p["team"],
                "type": "Drafted",
                "status": "Extended",
                "signed": signed - 4,
                "years": 4,
                "value": old,
                "apy": old // 4,
                "guaranteed": old // 2,
                "earned": int(old * 0.8),
                "pct_earned": 0.8,
            }
        )
    return {
        "key": p["key"],
        "team": p["team"],
        "basis": "contract",
        "otc_url": None,
        "bio": {
            "birth_date": p["birth_date"],
            "height": rng.randint(70, 78),
            "weight": rng.randint(185, 330),
            "college": "Synthetic State",
            "jersey": str(rng.randint(1, 99)),
            "experience": season - signed + rng.randint(0, 4),
            "draft_year": signed - rng.randint(0, 4),
            "draft_round": rng.randint(1, 7),
            "draft_pick": rng.randint(1, 256),
            "draft_team": p["team"],
        },
        "deal": deal,
        "years": rows,
        "release": release,
        "history": history,
    }


def _fixture_dead_charges(teams: list[dict], total: int, rng: random.Random) -> list[dict]:
    """Synthetic dead money charges: a few big ones and a tail of small ones per team,
    listed to about 95% of `total` so the site's "not listed" line shows too."""
    positions = ["QB", "WR", "CB", "ED", "IDL", "LB", "S", "RB", "TE", "LT"]
    out: list[dict] = []
    for t in teams:
        weights = sorted((rng.random() ** 3 for _ in range(rng.randint(6, 14))), reverse=True)
        scale = total * 0.95 / sum(weights)
        for i, w in enumerate(weights):
            out.append(
                {
                    "team": t["team"],
                    "name": f"{t['team']} former {i + 1}",
                    "pos": rng.choice(positions),
                    "amount": int(w * scale) // 1000 * 1000,
                }
            )
    return out


def _fixture_history(
    players: list[dict], week: int, rng: random.Random
) -> tuple[list[dict], list[dict], list[dict]]:
    """A synthetic season of weekly statuses, so the trend chart and the week rosters
    it links to agree. The current week is each player's flag as it stands. A player on
    a reserve list went on it some weeks back; anyone else misses the odd game or is
    listed questionable now and then.
    """
    weekly: dict[int, list[dict]] = {w: [] for w in range(1, week + 1)}
    for p in players:
        reserve = p["flag"] == "inactive" and p["absence"] in ("season", "year")
        since = rng.randint(1, week) if reserve else week + 1
        for w in range(1, week + 1):
            if w == week:
                row = p
            elif w >= since:
                # Done for the year only once the injury was known to end it.
                absence = "year" if p["absence"] == "year" and w >= (since + week) / 2 else "season"
                row = {**p, "flag": "inactive", "absence": absence}
            elif p["flag"] == "unknown":
                row = p
            else:
                roll = rng.random()
                if roll < 0.05:
                    row = {**p, "flag": "inactive", "reason": "out", "absence": "week"}
                elif roll < 0.09:
                    row = {**p, "flag": "questionable", "reason": None, "absence": None}
                else:
                    row = {**p, "flag": "active", "reason": None, "absence": None}
            if row["flag"] != "inactive" or row["absence"] not in ("season", "year"):
                row = {**row, "outlook_basis": None, "outlook_note": None}
            weekly[w].append({**row, "week": w})
    history: list[dict] = []
    history_players: list[dict] = []
    history_groups: list[dict] = []
    for w, rows in weekly.items():
        df = pl.DataFrame(rows, infer_schema_length=None)
        money = (
            df.group_by("team")
            .agg(
                pl.col("cap").sum().alias("cap_total"),
                *[
                    pl.when(pl.col("flag") == f)
                    .then(pl.col("cap"))
                    .otherwise(0)
                    .sum()
                    .alias(f"cap_{f}")
                    for f in ("active", "questionable", "unknown")
                ],
                *[
                    pl.when((pl.col("flag") == "inactive") & (pl.col("absence") == a))
                    .then(pl.col("cap"))
                    .otherwise(0)
                    .sum()
                    .alias(f"cap_inactive_{a}")
                    for a in ("week", "season", "year")
                ],
            )
            .sort("team")
        )
        for t in _records(money):
            history.append({"week": w, "unit": "all", **t})
        if w < week:
            out = df.filter(pl.col("flag").is_in(["inactive", "questionable"]))
            history_players.extend(_records(out.select(HISTORY_PLAYER_FIELDS)))
            history_groups.extend(week_group_money(df))
    return history, history_players, history_groups
