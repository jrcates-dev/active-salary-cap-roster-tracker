"""Health checks run after every export: stale sources, reconciliation, day-over-day drift.

The daily job publishes the site first and checks second, so a problem never takes the
site down; a failed check fails the workflow run afterwards, which emails the repo owner.

  error    a source stopped updating, or a team falls outside the reconciliation gate
           while the reference is fresh and no roster move explains it
  error    no game-day run read inactive lists last Sunday (checked the day after;
           a warning for the rest of the week): the outside scheduler stopped
  warning  teams that moved more than 1% from the OverTheCap reference since it was
           entered (trades, cuts, new contracts), a team's total moved more than 1%
           since the last published run, or the reference is more than 30 days old
  error    the OverTheCap pages have not been read for OTC_ERROR_HOURS: cap numbers,
           dead money and the reference totals are going stale
  warning  the OverTheCap pages are more than OTC_WARN_HOURS old, or were never read
           (the hand-entered tables stand in)
  warning  players who left a team this season with no cap number left in any source
  notice   known, disclosed gaps (data/reference/known_gaps_<season>.csv), dead money
           estimated for players released since the reference, and OverTheCap pages
           that failed today while an older copy stood in
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path

DRIFT_TOLERANCE = 0.01
REFERENCE_MAX_AGE_DAYS = 30
# The OverTheCap pages are read once a day; a day's miss is a warning, four an error.
OTC_WARN_HOURS = 36
OTC_ERROR_HOURS = 96
HAND_TABLES = "pipeline/src/captracker/data/reference/otc_team_totals_*.csv"


@dataclass
class Issue:
    level: str  # error | warning | notice
    title: str
    message: str


def team_totals(data: dict) -> dict[str, int]:
    return {s["team"]: int(s["cap_total"]) for s in data["summary"]}


def read_totals(path: Path) -> dict | None:
    """The totals file published with the previous site build, or None if unreadable."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("teams"), dict):
        return None
    return raw


def write_totals(path: Path, data: dict, totals: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "season": data["season"],
                "week": data["week"],
                "generated_at": data["generated_at"],
                "teams": totals,
            },
            indent=1,
        )
    )


def evaluate(
    *,
    week: int,
    freshness: dict,
    reconcile_report: dict | None,
    totals: dict[str, int],
    previous: dict | None,
    today: date | None = None,
    unpriced: list[dict] | None = None,
    estimated_dead: list[dict] | None = None,
    missed_gameday: date | None = None,
    otc_status: dict | None = None,
) -> list[Issue]:
    today = today or datetime.now(UTC).date()
    issues: list[Issue] = []

    # 1. Stale sources. A week of lag is normal (the roster file adds a week once the
    #    schedule reaches it); two weeks means nflverse stopped updating.
    for key, label in (("roster_week", "Weekly rosters"), ("injury_week", "Injury reports")):
        have = freshness.get(key)
        if week > 1 and (have is None or have < week - 1):
            issues.append(
                Issue(
                    "error",
                    f"{label} are stale",
                    f"{label} stop at week {have or 'none'} but the schedule is at week {week}.",
                )
            )

    # 2. Reconciliation against OverTheCap's totals (read daily, or hand-entered).
    from_pages = bool(otc_status and otc_status.get("reference_from_pages"))
    refresh = (
        "the next daily OverTheCap read re-checks them"
        if from_pages
        else f"refresh {HAND_TABLES} to re-check them"
    )
    if reconcile_report:
        as_of = reconcile_report.get("reference_as_of")
        moved: list[str] = []
        for t in reconcile_report["teams"]:
            if not t["ok"]:
                allowed = max(reconcile_report["tolerance"], t.get("allowance") or 0)
                issues.append(
                    Issue(
                        "error",
                        f"{t['team']} outside the reconciliation gate",
                        f"{t['team']} counts ${t['nflverse_total']:,} against OverTheCap's "
                        f"${t['otc_active']:,} ({t['diff_pct']:+.1%}, allowed {allowed:.1%}), "
                        f"and no roster move since {as_of} explains it. Check the contracts "
                        "file and the weekly roster against the team's OverTheCap page.",
                    )
                )
            elif t.get("moved"):
                why = f": {', '.join(t['moves'][:3])}" if t.get("moves") else ""
                moved.append(f"{t['team']} {t['diff_pct']:+.1%}{why}")
            elif t.get("allowance"):
                issues.append(
                    Issue(
                        "notice",
                        f"{t['team']} known gap",
                        f"{t['team']} is {t['diff_pct']:+.1%} from OverTheCap, inside its "
                        f"disclosed allowance of {t['allowance']:.1%}.",
                    )
                )
        if moved:
            issues.append(
                Issue(
                    "warning",
                    f"{len(moved)} team{'' if len(moved) == 1 else 's'} moved since the "
                    "OverTheCap reference",
                    f"These teams are more than 1% from OverTheCap's {as_of} figures: "
                    + "; ".join(moved)
                    + ". Trades, cuts and new contracts move a team's total and OverTheCap's "
                    f"figure together, so the old figure cannot check them; {refresh}.",
                )
            )
        try:
            age = (today - date.fromisoformat(as_of)).days if as_of else None
        except ValueError:
            age = None
        if age is not None and age > REFERENCE_MAX_AGE_DAYS and not from_pages:
            issues.append(
                Issue(
                    "warning",
                    "OverTheCap reference is getting old",
                    f"The hand-entered team totals (dead money, cap space) are {age} days old. "
                    "Refresh pipeline/src/captracker/data/reference/otc_team_totals_*.csv.",
                )
            )

    # 3. Players who left a team this season whose cap number no free source still has.
    if unpriced:
        names = [
            f"{u['name']} ({u['team']}, last on the books week {u['last_week']})" for u in unpriced
        ]
        plural = "" if len(unpriced) == 1 else "s"
        issues.append(
            Issue(
                "warning",
                f"{len(unpriced)} departed player{plural} with no cap number",
                "These players left a team after OverTheCap dropped their deal's seasons; the "
                "cap memory never saw them and no archived copy of the team's OverTheCap page "
                "lists them, so the weeks they were on the books leave them out: "
                + "; ".join(names[:8])
                + ". Add each with his cap number to "
                "pipeline/src/captracker/data/departed_<season>.csv.",
            )
        )

    # 4. Dead money estimated for players released since the reference was read.
    if estimated_dead:
        names = [f"{c['name']} ({c['team']}, ${c['amount'] / 1e6:.1f}M)" for c in estimated_dead]
        issues.append(
            Issue(
                "notice",
                "Dead money estimated for recent releases",
                "; ".join(names[:8]) + ". These stay estimates until OverTheCap lists the charge.",
            )
        )

    # 5. Day-over-day drift against the last published run.
    if previous:
        moved = []
        for team, now in sorted(totals.items()):
            before = previous["teams"].get(team)
            if before and abs(now - before) / before > DRIFT_TOLERANCE:
                moved.append(f"{team} {before / 1e6:.1f}M -> {now / 1e6:.1f}M")
        if moved:
            issues.append(
                Issue(
                    "warning",
                    "Team totals moved more than 1% since the last run",
                    "; ".join(moved)
                    + ". A trade, signing or release explains most moves; if none does, "
                    "check the contracts file.",
                )
            )

    # 6. Game-day runs. cron-job.org starts them; if its token expires or the job is
    #    paused, Sunday's inactives never reach the site and nothing else says so.
    #    Loud (an error, which emails) the day after; a warning for the rest of the week.
    if missed_gameday:
        day = f"{missed_gameday:%a %b} {missed_gameday.day}"
        issues.append(
            Issue(
                "error" if (today - missed_gameday).days <= 1 else "warning",
                f"No game-day run on {day}",
                f"No run read the inactive lists for {day}'s games, so the site showed "
                "Friday's injury report all day. Check the cron-job.org job that starts the "
                'gameday runs (README, "Game-day refreshes"): its GitHub token may have '
                "expired or the job may be paused.",
            )
        )
    # 7. The daily OverTheCap read.
    if otc_status is not None:
        hours = otc_status.get("age_hours")
        if not otc_status.get("enabled", True) and not otc_status.get("read"):
            issues.append(
                Issue(
                    "notice",
                    "OverTheCap read is off",
                    "The daily OverTheCap read is switched off (repository variable OTC_READ), "
                    "so team totals and dead money come from the hand-entered tables "
                    f"({HAND_TABLES}) and new deals count at estimates.",
                )
            )
        elif not otc_status.get("read") or hours is None:
            issues.append(
                Issue(
                    "warning",
                    "OverTheCap pages not read",
                    "No OverTheCap read is available (the `captracker otc` step failed and no "
                    "published copy exists), so team totals and dead money come from the "
                    f"hand-entered tables ({HAND_TABLES}) and new deals count at estimates.",
                )
            )
        elif hours > OTC_WARN_HOURS:
            issues.append(
                Issue(
                    "error" if hours > OTC_ERROR_HOURS else "warning",
                    "OverTheCap pages are stale",
                    f"The oldest OverTheCap page behind this build was read {hours / 24:.1f} "
                    "days ago; every daily read since failed and the last good copy stood in. "
                    "Check the `Read OverTheCap` step's log: the site may be blocking the "
                    "runner, or a page changed shape.",
                )
            )
        elif otc_status.get("errors"):
            errs = otc_status["errors"]
            issues.append(
                Issue(
                    "notice",
                    f"{len(errs)} OverTheCap page{'' if len(errs) == 1 else 's'} kept from an "
                    "earlier read",
                    "; ".join(errs[:6]) + ".",
                )
            )
    return issues


def write_report(path: Path, issues: list[Issue]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    status = "fail" if any(i.level == "error" for i in issues) else "ok"
    path.write_text(
        json.dumps(
            {
                "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "status": status,
                "issues": [asdict(i) for i in issues],
            },
            indent=2,
        )
    )


def read_report(path: Path) -> list[Issue]:
    raw = json.loads(path.read_text())
    return [Issue(**i) for i in raw["issues"]]


def format_issues(issues: list[Issue]) -> str:
    if not issues:
        return "health: all checks passed"
    return "\n".join(f"health {i.level.upper()}: {i.title}. {i.message}" for i in issues)


def publish_to_github(issues: list[Issue]) -> bool:
    """Annotations, a step summary and a `status` output when running in Actions.

    Returns True when any check failed.
    """
    failed = any(i.level == "error" for i in issues)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for i in issues:
            print(f"::{i.level} title={i.title}::{i.message}")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            lines = ["## Data health", ""]
            lines += [f"- **{i.level}**: {i.title}. {i.message}" for i in issues] or [
                "All checks passed."
            ]
            with open(summary, "a") as fh:
                fh.write("\n".join(lines) + "\n")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as fh:
                fh.write(f"status={'fail' if failed else 'ok'}\n")
    return failed
