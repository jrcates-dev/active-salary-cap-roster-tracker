"""What happened on the field in each finished game, for the matchup scorecard.

The site sets each game's money edges (offensive line against the defensive front,
and so on) against the plays that followed, from nflverse's weekly team stats:

  line of scrimmage           sacks per dropback, and QB hits
  pass catchers vs coverage   yards per target
  backfield vs linebackers    yards per carry (every run, the quarterback's too)
  quarterback vs pass defense EPA per dropback

Counts are exported raw, one row per offense per game, so the site can pool them into
league rates and per-edge rates without rounding twice.
"""

from __future__ import annotations

import logging

import polars as pl

from . import teams

log = logging.getLogger(__name__)

RESULT_FIELDS = [
    "game_id",
    "week",
    "team",
    "opp",
    "dropbacks",
    "sacks",
    "qb_hits",
    "carries",
    "rush_yards",
    "targets",
    "rec_yards",
    "pass_epa",
]


def team_results(stats: pl.DataFrame, season: int) -> list[dict]:
    """One row per offense per regular-season game played, with the defense's QB hits."""
    if stats.is_empty():
        return []
    abbr = lambda c: pl.col(c).replace(teams.LEGACY_ABBR)  # noqa: E731
    reg = stats.filter((pl.col("season") == season) & (pl.col("season_type") == "REG"))
    hits = reg.select(
        "game_id",
        abbr("opponent_team").alias("team"),
        pl.col("def_qb_hits").fill_null(0).cast(pl.Int64).alias("qb_hits"),
    )
    off = reg.select(
        "game_id",
        pl.col("week").cast(pl.Int64),
        abbr("team").alias("team"),
        abbr("opponent_team").alias("opp"),
        (pl.col("attempts").fill_null(0) + pl.col("sacks_suffered").fill_null(0))
        .cast(pl.Int64)
        .alias("dropbacks"),
        pl.col("sacks_suffered").fill_null(0).cast(pl.Int64).alias("sacks"),
        pl.col("carries").fill_null(0).cast(pl.Int64),
        pl.col("rushing_yards").fill_null(0).cast(pl.Int64).alias("rush_yards"),
        pl.col("targets").fill_null(0).cast(pl.Int64),
        pl.col("receiving_yards").fill_null(0).cast(pl.Int64).alias("rec_yards"),
        pl.col("passing_epa").fill_null(0.0).round(2).alias("pass_epa"),
    )
    return (
        off.join(hits, on=["game_id", "team"], how="left")
        .with_columns(pl.col("qb_hits").fill_null(0))
        .select(RESULT_FIELDS)
        .sort(["week", "game_id", "team"])
        .to_dicts()
    )


def load_results(season: int) -> list[dict]:
    """The season's results so far, or none when nflverse has no file for it yet."""
    from . import sources

    try:
        stats = sources.read("stats_team", season)
    except RuntimeError as exc:  # no file before week 1, or a download hiccup
        log.warning("no team stats for %s: %s", season, exc)
        return []
    return team_results(stats, season)
