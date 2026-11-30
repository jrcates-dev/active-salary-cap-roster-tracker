"""Command-line entry point: captracker <command> [--season N] [--week N]."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from . import (
    contract_detail,
    contracts,
    crosswalk,
    departed,
    depth,
    estimates,
    gameday,
    health,
    otc,
    reconcile,
    results,
    rollup,
    rosters,
    snapshot,
    sources,
    summary,
    teams,
)
from .config import DEFAULT_SEASON, OUT_DIR, WEB_DATA, WEB_PUBLIC

log = logging.getLogger("captracker")


def cmd_fetch(args: argparse.Namespace) -> int:
    paths = sources.fetch_all(args.season, force=args.force)
    for name, path in paths.items():
        print(f"{name:<16} {path}")
    return 0


def cmd_check_contracts(args: argparse.Namespace) -> int:
    df = sources.read("contracts")
    info = contracts.describe_cap_fields(df, args.season)
    print(json.dumps(info, indent=2))
    return 0 if info["has_per_year_cap_number"] else 1


def _gameday_doc(season: int, week: int, path: Path | None = None) -> dict | None:
    """The gameday lists for this week, if a `gameday` run left them."""
    doc = gameday.read(path or gameday.DEFAULT_PATH)
    if doc and doc.get("season") == season and doc.get("week") == week:
        return doc
    return None


def _otc_doc(season: int, path: Path | None = None) -> dict | None:
    """The OverTheCap pages the `otc` command read, if they are for this season."""
    doc = otc.read(path or otc.default_path(season))
    return doc if doc and doc.get("season") == season else None


def _archived(doc: dict | None) -> pl.DataFrame | None:
    """Departed players priced from archived OverTheCap pages, in the hand table's shape."""
    rows = (doc or {}).get("archived") or []
    if not rows:
        return None
    return pl.DataFrame(
        rows,
        schema={
            "team": pl.String,
            "gsis_id": pl.String,
            "player": pl.String,
            "cap_number": pl.Int64,
            "source": pl.String,
            "checked": pl.String,
        },
    )


def _shared_frames(
    season: int,
    week: int | None,
    memory_path: Path | None = None,
    otc_doc: dict | None = None,
) -> dict:
    """Everything that does not depend on the week being rolled up."""
    games = sources.read("games")
    wk = week or rosters.current_week(games, season)
    roster_raw = sources.read("rosters_weekly", season)
    injuries = sources.read("injuries", season)
    contract_file = sources.read("contracts")
    gameday_doc = _gameday_doc(season, wk)
    status = rosters.player_week_status(
        roster_raw,
        injuries,
        season,
        games=games,
        through_week=wk,
        outlook=rosters.load_season_outlook(season),
        gameday=gameday.to_frame(gameday_doc),
    )
    cy = contracts.load_contract_years(season, contract_file)
    cy = crosswalk.fill_gsis_by_name(cy, roster_raw)
    nick_to_abbr = teams.nick_to_abbr(teams.load_teams())
    # OverTheCap's team pages are fresher than the contracts file built from its player
    # pages: new deals, restructures and signings show there first.
    otc_counts: dict[str, int] = {}
    if otc_doc and otc_doc.get("teams"):
        cy, otc_counts = otc.overlay(
            cy,
            otc.roster_frame(otc_doc, contract_file, roster_raw, season),
            contract_file,
            season,
            nick_to_abbr,
        )
        log.info(
            "OverTheCap team pages: %s",
            ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in otc_counts.items()),
        )
    cy = cy.with_columns(
        pl.lit(False).alias("departed"), pl.lit(None, dtype=pl.String).alias("departed_from")
    )
    # Players who left a team this season keep their cap row for the weeks they were there.
    memory = departed.read_memory(memory_path, season)
    gone, unpriced = departed.departed_rows(
        contract_file,
        cy,
        status,
        season,
        wk,
        nick_to_abbr,
        memory=memory,
        hand=departed.load_hand_table(season),
        archived=_archived(otc_doc),
    )
    if not gone.is_empty():
        log.info(
            "departed: %d cap rows kept for players who left a team (%s)",
            gone.height,
            ", ".join(f"{k}: {v}" for k, v in gone["departed_from"].value_counts().iter_rows()),
        )
        cy = pl.concat([cy, gone])
    return {
        "season": season,
        "week": wk,
        "games": games,
        "teams": teams.load_teams(),
        "players": sources.read("players"),
        "roster_raw": roster_raw,
        "injuries": injuries,
        "contract_file": contract_file,
        "contract_years_base": cy,
        "memory": memory,
        "otc": otc_doc,
        "otc_counts": otc_counts,
        "unpriced_departures": unpriced,
        "outlook": contracts.load_contract_outlook(season),
        "status": status,
        "depth_chart": depth.load_chart(season),
        "gameday": gameday_doc,
    }


def _week_frames(shared: dict, week: int) -> dict:
    """Contract rows, fact table and rollup for one week."""
    season = shared["season"]
    est = estimates.estimate_missing(
        shared["contract_years_base"], shared["roster_raw"], season, week
    )
    cy = contracts.with_player_key(pl.concat([shared["contract_years_base"], est]))
    cw = crosswalk.build_crosswalk(shared["players"], cy)
    grouped = rollup.assign_groups(cy, cw)
    fact = rollup.player_week_cap(grouped, shared["status"], week)
    return {"contract_years": cy, "crosswalk": cw, "fact": fact, "rollup": rollup.rollup(fact)}


def team_week_info(shared: dict, week: int) -> pl.DataFrame:
    """Per team for one week: plays?, game final?, injury report out?, roster projected?"""
    season = shared["season"]
    all_teams = shared["teams"].select("team")
    tg = (
        rosters.team_games(shared["games"], season)
        .filter(pl.col("week") == week)
        .select("team", "opponent", "game_final", pl.lit(True).alias("has_game"))
        .unique("team")
    )
    inj = shared["injuries"]
    reported = (
        inj.filter(
            (pl.col("season") == season) & (pl.col("game_type") == "REG") & (pl.col("week") == week)
        )
        .select(pl.col("team").replace(teams.LEGACY_ABBR))
        .unique()
        .with_columns(pl.lit(True).alias("has_report"))
    )
    projected = (
        shared["status"]
        .filter(pl.col("week") == week)
        .group_by("team")
        .agg(pl.col("projected").any())
    )
    return (
        all_teams.join(tg, on="team", how="left")
        .join(reported, on="team", how="left")
        .join(projected, on="team", how="left")
        .with_columns(
            pl.col("has_game").fill_null(False),
            pl.col("game_final").fill_null(False),
            pl.col("has_report").fill_null(False),
            pl.col("projected").fill_null(False),
        )
    )


def _build_frames(
    season: int, week: int | None, memory_path: Path | None = None, otc_path: Path | None = None
) -> dict:
    doc = _otc_doc(season, otc_path)
    shared = _shared_frames(season, week, memory_path, doc)
    wk = shared["week"]
    w = _week_frames(shared, wk)
    # The league cap space page as the pipeline read it; the hand-entered table when
    # that read is missing.
    ref = otc.reference_frame(doc, shared["teams"])
    if ref is None:
        try:
            ref = reconcile.load_reference(season)
        except FileNotFoundError:
            ref = None
    tw = team_week_info(shared, wk)
    return {
        **shared,
        **w,
        "reference": ref,
        "team_week": tw,
        "team_summary": summary.team_summary(
            w["rollup"], w["fact"], ref, rollup.team_status_weeks(shared["status"], wk), tw
        ),
        "position_groups": rollup.position_groups_table(),
    }


def _since_week(f: dict) -> int | None:
    """The week the OverTheCap reference describes, or None without one."""
    if f["reference"] is None:
        return None
    as_of = reconcile.reference_date(f["reference"])
    return reconcile.reference_week(f["games"], f["season"], as_of) if as_of else None


def _reconcile(f: dict) -> reconcile.ReconcileReport | None:
    if f["reference"] is None:
        return None
    since = _since_week(f)
    # Count moves from the roster before the reference week: the weekly roster file and
    # the day the reference was read rarely line up within a week, so a cut or trade
    # that week may or may not be in OverTheCap's figure.
    base = max(since - 1, 1) if since else None
    moves = (
        reconcile.roster_moves(
            f["status"],
            f["fact"],
            base,
            f["week"],
            sizes=reconcile.contract_sizes(f["contract_file"]),
        )
        if base and base < f["week"]
        else {}
    )
    return reconcile.reconcile(
        _team_totals(f["rollup"]),
        f["reference"],
        f["season"],
        known_gaps=reconcile.load_known_gaps(f["season"]),
        moves=moves,
        since_week=since,
        today=datetime.now(UTC).date(),
    )


def _history(f: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Every week of the season up to the current one: team and unit totals, the
    players who were out or questionable in each earlier week, and each earlier week's
    money per position group (for those games' matchup edges).

    Past weeks are rebuilt from the nflverse files, which keep every week's roster and
    injury report, so nothing has to be stored between runs and each daily run adds
    the week just played. Cap numbers are today's. The current week's players are
    already in the snapshot's `players`, so they are not repeated here.
    """
    from . import export

    rows: list[pl.DataFrame] = []
    out_players: list[dict] = []
    groups: list[dict] = []
    for week in range(1, f["week"] + 1):
        if week == f["week"]:
            roll = f["rollup"]
        else:
            w = _week_frames(f, week)
            roll = w["rollup"]
            roles = depth.roles_for(f["depth_chart"], f["status"], f["games"], f["season"], week)
            out_players.extend(export.week_out_players(w["fact"], f["season"], roles))
            groups.extend(
                export.week_group_money(export.player_records(w["fact"], f["season"], roles))
            )
        rows.append(roll.filter(pl.col("level").is_in(["team", "unit"])))
    if not rows:
        return [], [], []
    totals = (
        pl.concat(rows)
        .select(
            "week",
            "team",
            "unit",
            "cap_total",
            "cap_active",
            "cap_questionable",
            "cap_inactive_week",
            "cap_inactive_season",
            "cap_inactive_year",
            "cap_unknown",
        )
        .sort(["week", "team", "unit"])
        .to_dicts()
    )
    return totals, out_players, groups


def _team_totals(roll: pl.DataFrame) -> pl.DataFrame:
    return roll.filter(pl.col("level") == "team").select("team", "cap_total", "players")


def _memory_path(args: argparse.Namespace) -> Path | None:
    return Path(args.cap_memory) if getattr(args, "cap_memory", None) else None


def _otc_path(args: argparse.Namespace) -> Path | None:
    return Path(args.otc) if getattr(args, "otc", None) else None


def _otc_status(f: dict) -> dict:
    """How current the OverTheCap figures behind this build are, for the health check."""
    doc = f["otc"]
    ref = f["reference"]
    from_pages = ref is not None and "read by the pipeline" in str(ref["source"][0])
    return {
        # The workflow reads OverTheCap only when the repository variable OTC_READ is "on".
        "enabled": os.environ.get("OTC_READ", "on") != "off",
        "read": doc is not None,
        "reference_from_pages": from_pages,
        "age_hours": otc.age_hours(doc),
        "errors": (doc or {}).get("errors", []),
        "counts": f.get("otc_counts", {}),
    }


def cmd_build(args: argparse.Namespace) -> int:
    f = _build_frames(args.season, args.week, _memory_path(args), _otc_path(args))
    report = None
    rep = _reconcile(f)
    if rep is not None:
        report = rep.to_dict()
        print(reconcile.format_report(rep))
    else:
        log.warning("no OTC reference for %s; skipping reconciliation", args.season)
    out = snapshot.write_snapshot(
        f["season"],
        f["week"],
        teams=f["teams"],
        position_groups=f["position_groups"],
        crosswalk=f["crosswalk"],
        contract_years=f["contract_years"],
        player_week_status=f["status"],
        fact=f["fact"],
        rollup=f["rollup"],
        team_summary=f["team_summary"],
        reconcile_report=report,
    )
    print(f"snapshot written to {out}")
    if report and not report["passed"] and not args.allow_drift:
        print("reconciliation failed; pass --allow-drift to write anyway", file=sys.stderr)
        return 2
    return 0


def _max_week(df: pl.DataFrame, season: int) -> int | None:
    reg = df.filter((pl.col("season") == season) & (pl.col("game_type") == "REG"))
    return None if reg.is_empty() else int(reg["week"].max())


def cmd_export(args: argparse.Namespace) -> int:
    from . import export

    f = _build_frames(args.season, args.week, _memory_path(args), _otc_path(args))
    rep = _reconcile(f)
    report = rep.to_dict() if rep is not None else None
    history, history_players, history_groups = ([], [], []) if args.fixture else _history(f)
    freshness = {
        "schedule_week": f["week"],
        "roster_week": _max_week(f["roster_raw"], f["season"]),
        "injury_week": _max_week(f["injuries"], f["season"]),
        "reference_as_of": report["reference_as_of"] if report else None,
    }
    dead_charges = otc.dead_charges(f["otc"], f["contract_file"], departed.MIN_LISTED_CHARGE)
    if dead_charges is None:
        dead_charges = reconcile.load_dead_charges(f["season"])
    estimated = departed.provisional_dead(
        f["fact"], f["status"], f["roster_raw"], f["week"], _since_week(f), dead_charges
    )
    dead_charges = export.with_estimated_dead(dead_charges, estimated)
    data = export.build_export(
        season=f["season"],
        week=f["week"],
        teams=f["teams"],
        team_summary=export.add_estimated_dead(f["team_summary"], estimated),
        rollup=f["rollup"],
        fact=f["fact"],
        games=f["games"],
        reconcile_report=report,
        freshness=freshness,
        history=history,
        history_players=history_players,
        history_groups=history_groups,
        results=results.load_results(f["season"]),
        depth_roles=depth.roles_for(
            f["depth_chart"], f["status"], f["games"], f["season"], f["week"]
        ),
        dead_charges=dead_charges,
        outlook=f["outlook"],
        contracts=contract_detail.load_contract_details(f["fact"], f["season"]),
        gameday=gameday.site_summary(f["gameday"]),
    )
    out = Path(args.out)
    if args.fixture:
        data = export.build_fixture(data)
    export.write_export(data, out)
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KB, {len(data['players'])} players)")
    if args.fixture:
        return 0

    totals = health.team_totals(data)
    previous = health.read_totals(Path(args.previous_totals)) if args.previous_totals else None
    issues = health.evaluate(
        week=f["week"],
        freshness=freshness,
        reconcile_report=report,
        totals=totals,
        previous=previous,
        unpriced=f["unpriced_departures"],
        estimated_dead=estimated,
        otc_status=_otc_status(f),
        missed_gameday=gameday.missed_sunday(
            gameday.read(gameday.DEFAULT_PATH),
            f["games"],
            f["season"],
            datetime.now(gameday.EASTERN).date(),
        ),
    )
    if args.memory_out:
        n = departed.write_memory(
            Path(args.memory_out), f["memory"], f["contract_years_base"], f["season"]
        )
        print(f"cap memory: {n} rows -> {args.memory_out}")
    if args.otc_out and f["otc"]:
        otc.write(f["otc"], Path(args.otc_out))
        print(f"OverTheCap pages -> {args.otc_out}")
    health.write_totals(Path(args.totals_out), data, totals)
    health.write_report(Path(args.health_out), issues)
    print(health.format_issues(issues))
    return 0


def cmd_gameday(args: argparse.Namespace) -> int:
    """Read the gameday inactive lists for games in their window; write data/gameday.json.

    In GitHub Actions it also sets a `changed` output, so a game-day run can skip the
    rebuild when no list moved since the last published document.
    """
    games = sources.read("games")
    week = args.week or rosters.current_week(games, args.season)
    previous = gameday.read(Path(args.previous)) if args.previous else None
    now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else None
    doc = gameday.collect(
        games=games,
        players=sources.read("players"),
        season=args.season,
        week=week,
        now=now or datetime.now(UTC),
        previous=previous,
    )
    gameday.write(doc, Path(args.out))
    moved = gameday.changed(doc, previous)
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    for game_id in doc["missing"]:
        msg = f"No gameday list from ESPN for {game_id}; the site shows Friday's report."
        print(f"::warning title=Gameday list missing::{msg}" if in_actions else msg)
    for g in doc["games"]:
        lists = ", ".join(
            (
                f"{t['team']} {len(t['inactive'])} out, {len(t.get('carried', []))} carried"
                if t["posted"]
                else f"{t['team']} not yet"
            )
            for t in g["teams"]
        )
        print(f"{g['game_id']}: {lists}{' (frozen at kickoff)' if g.get('frozen') else ''}")
    if not doc["games"]:
        print("no game in its inactives window")
    print(f"lists changed since the last published run: {'yes' if moved else 'no'}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as fh:
            fh.write(f"changed={'true' if moved else 'false'}\n")
            fh.write(f"games={len(doc['games'])}\n")
    return 0


def cmd_otc(args: argparse.Namespace) -> int:
    """Read OverTheCap's league cap space page and every team's cap page.

    A run with `--max-age-hours` reuses `--previous` (the copy published with the site)
    when it is younger than that, so game-day rebuilds do not read the pages again.
    Then any departed player nothing prices is looked up on archived team pages.
    """
    season = args.season
    previous = otc.read(Path(args.previous)) if args.previous else None
    if previous and previous.get("season") != season:
        previous = None
    age = otc.age_hours(previous)
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    if previous and args.max_age_hours and age is not None and age < args.max_age_hours:
        doc = previous
        print(f"reusing the OverTheCap pages read {age:.1f} hours ago")
    else:
        doc = otc.fetch(season, teams.load_teams(), previous)
        good = len(doc["teams"]) - sum(1 for e in doc["errors"] if not e.startswith("salary"))
        print(f"read OverTheCap: league table and {good} of 32 team pages")
        for e in doc["errors"]:
            msg = f"OverTheCap page not read, kept the last good copy: {e}"
            print(f"::warning title=OverTheCap read::{msg}" if in_actions else msg)
    if not args.no_archive:
        shared = _shared_frames(season, args.week, _memory_path(args), doc)
        if shared["unpriced_departures"]:
            found = otc.archive_backfill(
                doc,
                shared["unpriced_departures"],
                shared["games"],
                shared["teams"],
                shared["contract_file"],
                season,
            )
            print(
                f"archived team pages: priced {len(found)} of "
                f"{len(shared['unpriced_departures'])} departed players"
            )
            for r in found:
                print(f"  {r['player']} ({r['team']}): ${r['cap_number']:,} from {r['source']}")
    out = Path(args.out) if args.out else otc.default_path(season)
    otc.write(doc, out)
    print(f"wrote {out}")
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    issues = health.read_report(Path(args.report))
    print(health.format_issues(issues))
    failed = health.publish_to_github(issues)
    return 1 if failed and args.strict else 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    f = _build_frames(args.season, args.week, _memory_path(args), _otc_path(args))
    rep = _reconcile(f)
    if rep is None:
        print(f"no OTC reference file for {args.season}", file=sys.stderr)
        return 1
    print(reconcile.format_report(rep))
    return 0 if rep.passed else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="captracker")
    parser.add_argument("--season", type=int, default=DEFAULT_SEASON)
    parser.add_argument("--week", type=int, default=None)
    parser.add_argument(
        "--cap-memory",
        default=None,
        help="cap_memory.json from the last published run: cap rows of players who left a team",
    )
    parser.add_argument(
        "--otc",
        default=None,
        help="OverTheCap pages read by `captracker otc` (default data/otc_<season>.json)",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("fetch", help="download nflverse source files")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("check-contracts", help="day-one check of the contracts file")
    p.set_defaults(func=cmd_check_contracts)

    p = sub.add_parser("build", help="build the week's snapshot")
    p.add_argument("--allow-drift", action="store_true")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("reconcile", help="compare team totals with the OTC reference")
    p.set_defaults(func=cmd_reconcile)

    p = sub.add_parser("export", help="write the JSON snapshot the web app reads")
    p.add_argument("--out", default=str(WEB_DATA / "snapshot.json"))
    p.add_argument(
        "--fixture", action="store_true", help="replace player data with synthetic values"
    )
    p.add_argument(
        "--previous-totals",
        default=None,
        help="totals.json from the last published run, for the day-over-day drift check",
    )
    p.add_argument(
        "--totals-out",
        default=str(WEB_PUBLIC / "data" / "totals.json"),
        help="where to write this run's team totals (published with the site)",
    )
    p.add_argument("--health-out", default=str(OUT_DIR / "health.json"))
    p.add_argument(
        "--memory-out",
        default=str(WEB_PUBLIC / "data" / "cap_memory.json"),
        help="where to write the cap memory (published with the site for the next run)",
    )
    p.add_argument(
        "--otc-out",
        default=str(WEB_PUBLIC / "data" / "otc.json"),
        help="where to publish the OverTheCap pages read (for the next run's fallback)",
    )
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("otc", help="read OverTheCap's cap pages (league and 32 teams)")
    p.add_argument("--out", default=None, help="default data/otc_<season>.json")
    p.add_argument(
        "--previous",
        default=None,
        help="otc.json from the last published run: the fallback for any page that fails",
    )
    p.add_argument(
        "--max-age-hours",
        type=float,
        default=0,
        help="reuse --previous instead of reading the pages when it is younger than this",
    )
    p.add_argument(
        "--no-archive",
        action="store_true",
        help="skip looking up unpriced departed players on archived team pages",
    )
    p.set_defaults(func=cmd_otc)

    p = sub.add_parser("gameday", help="read gameday inactive lists (ESPN, unofficial)")
    p.add_argument("--out", default=str(gameday.DEFAULT_PATH))
    p.add_argument(
        "--previous",
        default=None,
        help="data/gameday.json from the last published run, to keep lists frozen at kickoff",
    )
    p.add_argument("--now", default=None, help="pretend it is this UTC time (ISO 8601)")
    p.set_defaults(func=cmd_gameday)

    p = sub.add_parser("health", help="report the export's health checks (GitHub-aware)")
    p.add_argument("--report", default=str(OUT_DIR / "health.json"))
    p.add_argument("--strict", action="store_true", help="exit 1 when any check fails")
    p.set_defaults(func=cmd_health)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
