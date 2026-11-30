"""Players who left a team during the season.

When a player is released or traded, OverTheCap (and the nflverse contracts file built
from it) marks his deal inactive and drops its seasons from this year on. Past weeks
are rebuilt from today's files on every run, so without help he would vanish from every
week he played, and his cap charge would land nowhere until the hand-entered dead money
table is refreshed. This module puts both back:

- `departed_rows`: a cap row for each player on a team's books in some week this season
  who no longer has a contract row for that team. It counts only in the weeks the
  weekly roster has him there. The figure comes from, best first:

  1. `data/departed_<season>.csv`, typed in by hand from OverTheCap's player page;
  2. his team's OverTheCap page as the Internet Archive saved it while he was there
     (`otc.archive_backfill`, kept in the published `data/otc.json`);
  3. the cap memory, the published file (`data/cap_memory.json`) holding the last cap
     row each player had while his deal was active, which every run adds to;
  4. the inactive deal itself, when it still prices this season;
  5. for a deal signed this season with no priced seasons (most one-year deals), the
     same derivation as any new deal (`contracts.derive_first_year`).

  Anyone none of these can price is listed (`unpriced`) for the health check.

- `provisional_dead`: an estimated dead money charge for each player released since the
  OverTheCap reference was read and not yet in its dead money table.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from .config import PACKAGE_DATA
from .contracts import contract_years, derive_first_year
from .proration import ON_BOOKS, REGULAR_SEASON_WEEKS
from .rollup import team_status_weeks

log = logging.getLogger(__name__)

# Accrued seasons that make a player a vested veteran (CBA Article 8). A vested veteran
# on the Week 1 roster has his salary for the season guaranteed, so releasing him later
# leaves the whole season's charge on the cap.
VESTED_SEASONS = 4

# OverTheCap itemizes dead money charges of $100K and up; smaller ones it folds into
# the total, and so does the site.
MIN_LISTED_CHARGE = 100_000

MEMORY_FIELDS = [
    "season",
    "team",
    "gsis_id",
    "otc_id",
    "player_name",
    "contract_position",
    "contract_team_label",
    "player_page",
    "year_signed",
    "contract_years",
    "contract_value",
    "contract_apy",
    "contract_guaranteed",
    "apy_cap_pct",
    "base_salary",
    "prorated_bonus",
    "option_bonus",
    "roster_bonus",
    "workout_bonus",
    "per_game_roster_bonus",
    "other_bonus",
    "guaranteed_salary",
    "cash_paid",
    "cap_number",
    "cap_pct",
    "cap_source",
    "ir_split",
]


def _key(df: pl.DataFrame) -> pl.DataFrame:
    return df.select("gsis_id", "team")


def on_books(status: pl.DataFrame, through_week: int) -> pl.DataFrame:
    """Every (player, team) on a team's books in some week up to `through_week`, with
    the first and last such week."""
    return (
        status.filter(
            (pl.col("week") <= through_week)
            & pl.col("roster_status").is_in(list(ON_BOOKS))
            & pl.col("gsis_id").is_not_null()
        )
        .group_by("gsis_id", "team")
        .agg(
            pl.col("week").min().alias("first_week"),
            pl.col("week").max().alias("last_week"),
            pl.col("week").n_unique().alias("weeks_on_books"),
            pl.col("player_name").last().alias("roster_name"),
        )
    )


# --- cap memory ---------------------------------------------------------------------


def read_memory(path: Path | None, season: int) -> pl.DataFrame | None:
    """The cap rows remembered from earlier runs, for `season`, or None."""
    if path is None or not path.exists():
        return None
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        log.warning("cap memory at %s is unreadable; ignoring it", path)
        return None
    rows = [r for r in doc.get("rows", []) if r.get("season") == season]
    if not rows:
        return None
    return pl.DataFrame(rows, infer_schema_length=None)


def write_memory(
    path: Path, previous: pl.DataFrame | None, contract_rows: pl.DataFrame, season: int
) -> int:
    """Remember every priced cap row this run saw, keeping earlier ones it no longer has.

    `contract_rows` are this run's rows (contract, derived and departed). A player's
    newest row wins; one the files dropped (a release) keeps the row he had last.
    Returns the number of rows written.
    """
    now = datetime.now(UTC).date().isoformat()
    current = (
        contract_rows.filter(
            pl.col("gsis_id").is_not_null()
            & pl.col("cap_source").is_in(["contract", "derived_rookie_scale"])
        )
        .select(MEMORY_FIELDS)
        .unique(["gsis_id", "team"], keep="first", maintain_order=True)
        .with_columns(pl.lit(now).alias("seen"))
    )
    rows = current.to_dicts()
    if previous is not None and not previous.is_empty():
        have = {(r["gsis_id"], r["team"]) for r in rows}
        rows += [r for r in previous.to_dicts() if (r.get("gsis_id"), r.get("team")) not in have]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"season": season, "updated": now, "rows": rows}, separators=(",", ":"))
    )
    return len(rows)


# --- departed rows ------------------------------------------------------------------


def load_hand_table(season: int) -> pl.DataFrame | None:
    """`data/departed_<season>.csv`: team, gsis_id, player, cap_number, source, checked."""
    path = PACKAGE_DATA / f"departed_{season}.csv"
    if not path.exists():
        return None
    df = pl.read_csv(path, comment_prefix="#", schema_overrides={"gsis_id": pl.String})
    return None if df.is_empty() else df


def _like(template: pl.DataFrame, df: pl.DataFrame, source: str) -> pl.DataFrame:
    """`df` in the shape of `template` (the contract rows), marked as departed."""
    out = df.with_columns(pl.lit(True).alias("departed"), pl.lit(source).alias("departed_from"))
    for c, dtype in template.schema.items():
        if c not in out.columns:
            out = out.with_columns(pl.lit(None, dtype=dtype).alias(c))
    return out.select(template.columns).cast(template.schema)


def departed_rows(
    contracts: pl.DataFrame,
    contract_rows: pl.DataFrame,
    status: pl.DataFrame,
    season: int,
    week: int,
    nick_to_abbr: dict[str, str],
    *,
    memory: pl.DataFrame | None = None,
    hand: pl.DataFrame | None = None,
    archived: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, list[dict]]:
    """Cap rows for players on a team's books this season with no contract row there.

    Returns the rows (shaped like `contract_rows`, `departed` true) and the players
    nothing could price, largest deal first.
    """
    template = contract_rows.with_columns(
        pl.lit(False).alias("departed"), pl.lit(None, dtype=pl.String).alias("departed_from")
    ).clear()
    books = on_books(status, week)
    missing = books.join(
        _key(contract_rows.drop_nulls("gsis_id")), on=["gsis_id", "team"], how="anti"
    )
    if missing.is_empty():
        return template, []

    found: list[pl.DataFrame] = []

    def take(rows: pl.DataFrame, source: str) -> None:
        nonlocal missing
        if rows.is_empty():
            return
        rows = rows.join(_key(missing), on=["gsis_id", "team"], how="semi").unique(
            ["gsis_id", "team"], keep="first", maintain_order=True
        )
        if rows.is_empty():
            return
        found.append(_like(template, rows, source))
        missing = missing.join(_key(rows), on=["gsis_id", "team"], how="anti")

    # 1. Typed in by hand, and 2. read from an archived OverTheCap team page.
    for table, source in ((hand, "hand"), (archived, "archive")):
        if table is None or missing.is_empty():
            continue
        take(
            table.select(
                pl.lit(season).cast(pl.Int32).alias("season"),
                "team",
                pl.col("gsis_id").cast(pl.String),
                pl.col("player").alias("player_name"),
                pl.col("cap_number").cast(pl.Int64),
                pl.lit("contract").alias("cap_source"),
                pl.lit(False).alias("ir_split"),
            ),
            source,
        )

    # 3. Remembered from an earlier run.
    if memory is not None and not missing.is_empty():
        take(memory.drop("seen", strict=False), "memory")

    # 4 and 5. The inactive deal, priced or derived.
    if not missing.is_empty():
        gone = contracts.filter(
            ~pl.col("is_active")
            & pl.col("gsis_id").is_in(missing["gsis_id"].unique().to_list())
            & (pl.col("year_signed") <= season)
        )
        if not gone.is_empty():
            priced = contract_years(gone, season, nick_to_abbr, active_only=False)
            take(priced.sort("year_signed", descending=True), "contract_file")
        if not missing.is_empty() and not gone.is_empty():
            derived = derive_first_year(
                gone.filter(pl.col("gsis_id").is_in(missing["gsis_id"].unique().to_list())),
                season,
                nick_to_abbr,
                set(),
                active_only=False,
            )
            if not derived.is_empty():
                take(derived, "derived")

    # 6. Traded: OverTheCap keeps only the new team's share of this season. Before the
    #    trade he was paid the same weekly salary, so his old team's figure is that share
    #    spread back over a full season. His old bonus proration is not in the file, so
    #    this is a floor.
    if not missing.is_empty():
        new_team = (
            contract_rows.filter(~pl.col("departed").fill_null(False))
            .drop_nulls("gsis_id")
            .join(
                books.select(
                    "gsis_id", "team", pl.col("first_week").alias("joined"), "weeks_on_books"
                ),
                on=["gsis_id", "team"],
                how="inner",
            )
            .select(
                "gsis_id",
                pl.col("team").alias("new_team"),
                "joined",
                (pl.col("cap_number") - pl.col("prorated_bonus").fill_null(0)).alias("salary_part"),
                *[c for c in contract_rows.columns if c not in ("team", "gsis_id", "cap_number")],
            )
        )
        traded = (
            missing.join(new_team, on="gsis_id", how="inner")
            .filter(
                (pl.col("new_team") != pl.col("team")) & (pl.col("joined") > pl.col("last_week"))
            )
            .with_columns(
                (
                    pl.col("salary_part")
                    * REGULAR_SEASON_WEEKS
                    / (REGULAR_SEASON_WEEKS - pl.col("joined") + 1).clip(1, REGULAR_SEASON_WEEKS)
                )
                .round(0)
                .cast(pl.Int64)
                .alias("cap_number"),
                pl.lit("contract").alias("cap_source"),
                pl.lit(0, dtype=pl.Int64).alias("prorated_bonus"),
            )
        )
        take(traded, "trade_estimate")

    # Practice squad churn is priced at the practice squad rate by the estimates; only
    # someone who was on the 53 or a reserve list is worth naming.
    unpriced = (
        missing.filter(pl.col("last_week") < week)
        .join(
            status.filter(pl.col("roster_status") != "DEV").select("gsis_id", "team").unique(),
            on=["gsis_id", "team"],
            how="semi",
        )
        .join(
            contracts.filter(pl.col("gsis_id").is_not_null())
            .sort("year_signed", descending=True)
            .unique("gsis_id", keep="first")
            .select("gsis_id", (pl.col("apy") * 1_000_000).round(0).cast(pl.Int64).alias("apy")),
            on="gsis_id",
            how="left",
        )
        .filter(pl.col("apy").fill_null(0) >= 1_000_000)
        .sort("apy", descending=True)
        .select(
            "team",
            "gsis_id",
            pl.col("roster_name").alias("name"),
            "last_week",
            "apy",
        )
        .to_dicts()
    )
    rows = pl.concat(found) if found else template
    return rows, unpriced


# --- provisional dead money ---------------------------------------------------------


def _norm(name: str | None) -> str:
    """A name reduced for matching across sources: lower case, letters only, no suffix."""
    s = re.sub(r"[^a-z ]", "", (name or "").lower())
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", s)
    return " ".join(s.split())


def provisional_dead(
    fact: pl.DataFrame,
    status: pl.DataFrame,
    roster_raw: pl.DataFrame,
    week: int,
    since_week: int | None,
    dead_charges: list[dict],
) -> list[dict]:
    """An estimated dead money charge per player released since the reference was read.

    `fact` is the current week's fact table; a released player's row is still in it,
    not counted. A player counts as released from a team when he was on its books in
    some week from `since_week` on and in no week since, and is on no other team's
    books now (a traded player's charge is his new team's cap, not dead money).
    OverTheCap's own dead money table wins: anyone already in it for that team is
    skipped.

    The charge: a vested veteran who was on the Week 1 roster has the whole season's
    salary guaranteed, so his full cap number stays. Anyone else leaves his bonus
    proration plus the salary paid for the weeks he was on the books.
    """
    if since_week is None:
        return []
    books = on_books(status, week)
    now = (
        status.join(team_status_weeks(status, week), on="team")
        .filter(pl.col("week") == pl.col("status_week"))
        .filter(pl.col("roster_status").is_in(list(ON_BOOKS)))
        .select("gsis_id", pl.col("team").alias("now_team"))
        .unique("gsis_id")
    )
    left = (
        books.filter((pl.col("last_week") >= since_week) & (pl.col("last_week") < week))
        .join(now, on="gsis_id", how="left")
        .filter(pl.col("now_team").is_null())
    )
    if left.is_empty():
        return []
    vested = (
        roster_raw.filter(pl.col("week") == 1)
        .select("gsis_id", (pl.col("years_exp").fill_null(0) >= VESTED_SEASONS).alias("vested"))
        .unique("gsis_id")
    )
    rows = (
        fact.filter(pl.col("cap_source") != "estimate_minimum")
        .select(
            "team",
            "gsis_id",
            pl.coalesce("name", "player_name").alias("name"),
            pl.coalesce("contract_position", "players_position").alias("pos"),
            pl.col("contract_cap_number").alias("cap"),
            pl.col("prorated_bonus").fill_null(0),
        )
        .unique(["gsis_id", "team"], keep="first")
        .join(left, on=["gsis_id", "team"], how="inner")
        .join(vested, on="gsis_id", how="left")
    )
    listed = {(c["team"], _norm(c["name"])) for c in dead_charges}
    out: list[dict] = []
    for r in rows.iter_rows(named=True):
        if (r["team"], _norm(r["name"])) in listed:
            continue
        cap = int(r["cap"] or 0)
        bonus = min(int(r["prorated_bonus"] or 0), cap)
        if r["vested"] and r["first_week"] == 1:
            amount = cap
        else:
            weeks = min(int(r["weeks_on_books"] or 0), REGULAR_SEASON_WEEKS)
            amount = bonus + round((cap - bonus) * weeks / REGULAR_SEASON_WEEKS)
        if amount < MIN_LISTED_CHARGE:
            continue
        out.append(
            {
                "team": r["team"],
                "name": r["name"],
                "pos": r["pos"],
                "amount": amount,
                "estimated": True,
                "released_week": int(r["last_week"]) + 1,
            }
        )
    return sorted(out, key=lambda c: (c["team"], -c["amount"]))
