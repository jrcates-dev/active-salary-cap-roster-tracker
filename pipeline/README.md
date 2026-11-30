# pipeline

Python 3.12 + polars ingestion for the salary cap tracker. It pulls the free nflverse
releases, normalizes them into the data model in `PLAN.md`, rolls cap dollars up by
team, unit and position group, and reconciles each team's total against OverTheCap's
published team figures before anything is written.

`captracker otc` can read OverTheCap's public cap pages once a day (the league cap space
page and the 32 team pages, 33 requests a couple of seconds apart) for what the free
contracts file lacks or has not caught up with: team totals, cap space, every dead money
charge, and the cap number of every player on a team's books. See "OverTheCap pages"
below. The daily workflow runs it only when the repository variable `OTC_READ` is `on`;
it is off until OverTheCap gives written consent (its terms bar systematic retrieval),
and meanwhile the hand-entered tables in `src/captracker/data/reference/` are the
reference. No Spotrac pages are fetched.

## Setup

```bash
cd pipeline
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
```

## Commands

```bash
captracker fetch                    # download nflverse files into data/raw/ (cached)
captracker check-contracts          # day-one check: what cap fields does the contracts file carry?
captracker build --season 2026      # contracts + rosters -> data/out/<season>/ (parquet + json)
captracker reconcile --season 2026  # compare team totals with the OTC reference; exit 2 if a team is outside the gate
captracker export                   # web/data/snapshot.json (gitignored), totals.json and data/out/health.json
captracker export --previous-totals prev.json   # same, plus the day-over-day drift check
captracker export --fixture --out ../web/data/fixture.json   # synthetic copy, safe to commit
captracker health                   # print the health report; in GitHub Actions also annotations and a status output
captracker gameday --previous prev_gameday.json   # gameday inactive lists (ESPN, unofficial) -> web/public/data/gameday.json
pytest                              # position mapping, accounting rules, week handling, rollup on a fixture
```

The week defaults to the schedule's current week: the earliest regular-season week with a
game still to play. `--week N` (before the command) overrides it.

## Health checks

`export` writes `data/out/health.json` and the daily job publishes the site first, then
fails the run if a check failed (which emails the repo owner):

- **Stale sources** (error): the roster or injury file is more than a week behind the schedule.
- **Reconciliation** (error): a team is outside 1% of OverTheCap's total, or outside its own
  allowance in `data/reference/known_gaps_<season>.csv` (none today).
- **Drift** (warning): a team's total moved more than 1% since the last published run.
- **OverTheCap read** (warning, then error): with `OTC_READ` on, the OverTheCap pages behind
  the build are more than 36 hours old (an error after 4 days), or no read is available and
  the hand-entered tables stand in. A page that failed today while an older copy stood in is
  a notice, and so is the read being switched off.
- **Old reference** (warning): while the read is off, the hand-entered OverTheCap table is
  more than 30 days old. Refresh it at least monthly, and after the trade deadline.
- **Departed players with no cap number** (warning): see "Players who left a team".

```bash
```

## Gameday inactives (unofficial)

Teams post their inactives 90 minutes before kickoff; nflverse only adds them (INA) to the
roster file after the game. `captracker gameday` reads them earlier from ESPN's per-game
rosters (`gameday.py`, the only code that knows ESPN's shape) and writes
`web/public/data/gameday.json`, which `build` and `export` pick up and the site publishes.

- **Field:** ESPN's `didNotPlay`. After games in Weeks 8 to 11 it flagged 545 of 547
  official inactives. Its `active` flag is false for everyone and is not used.
- **When a list counts:** until a team's new list is posted ESPN still shows last game's,
  so a list counts once it is due (kickoff minus 90 minutes) and names someone last
  game's list did not, or from kickoff minus 60 minutes whatever it holds.
- **Which flags count:** posting adds today's inactives to last game's flags without
  clearing them; those clear only as players take the field after kickoff. So only a
  player flagged now and not last game is inactive today. One flagged both times is
  `carried` in the document and gets no row, so the injury report decides. If last
  game's list can't be read, every flag is carried.
- **Frozen at kickoff:** during a game `didNotPlay` starts meaning "has not played yet",
  so a game under way keeps the last list seen before kickoff (`--previous` is the
  published `data/gameday.json`). Final games are left to nflverse's official INA rows.
- **What a list changes** (`rosters.player_week_status`): a newly flagged player on this
  week's injury report becomes inactive (`gameday_inactive`); a Questionable or Doubtful player
  listed and not flagged becomes active; a flagged player not on the report is a healthy
  scratch and stays active. Out, reserve lists and practice squad never change. Rows it
  settled carry `flag_source: "gameday"`, and the snapshot's `gameday` block says which
  games' lists are in.
- **When ESPN fails:** the game is left out (or keeps its last list) and the site shows
  Friday's report, as it did before.

## Players who left a team

OverTheCap drops a released or traded player's seasons from this year on, so the free
contracts file stops pricing him. `departed.py` keeps him on his old team's books for the
weeks the weekly roster has him there, priced from (best first): `data/departed_<season>.csv`
(by hand, from his OverTheCap page), his team's OverTheCap page as the Internet Archive
saved it while he was there (`otc.archive_backfill`), the cap memory (`data/cap_memory.json`, the cap row
every earlier run saw, published with the site and fetched by the next run via
`--cap-memory`), the inactive deal if it still prices this season, the derivation for a
one-year or new deal, and for a trade his new team's share spread back over a full season.
Anyone still unpriced is a health warning naming him.

Because every daily run overlays OverTheCap's team pages on the contracts file, the cap
memory holds the number each player had on the day before he left, so new departures are
priced without a lookup. The archive covers what the memory never saw (the backlog from
before the daily read, or a player signed and released between two runs): for each such
player the `otc` step reads the newest archived copies of his team's page from before his
release, up to 60 requests or 10 minutes a run, and keeps what it finds in `data/otc.json`.
A player no copy lists is tried again a week later.

A player released since OverTheCap's page was last read gets an estimated dead money
charge until OverTheCap lists it (normally the next day): a vested veteran on the Week 1
roster keeps his whole cap number; anyone else leaves his bonus proration plus the salary
paid for his weeks on the books.

## OverTheCap pages

`captracker otc` (`otc.py`) writes `data/otc_<season>.json`; `build` and `export` read it
(or `--otc PATH`), and `export` publishes it as `web/public/data/otc.json` so the next run
can fall back to it (`--previous`). What the pipeline takes from it:

- **Reference and dead money.** The league cap space table (cap space, active cap spending,
  dead money, player count) is the reconciliation reference, dated the day it was read; each
  team page's Dead Money table is the list of charges. The hand-entered CSVs in
  `data/reference/` stand in only when there is no read.
- **Cap numbers.** Everyone in a team page's season tables (active roster, practice squad,
  injured reserve, PUP and the other reserve lists) is matched to his gsis id through the
  contracts file's OverTheCap id, or by name on the team's weekly roster. A player whose row
  from the contracts file shows a different cap number (a restructure or new deal the file
  has not caught up with) takes the page's figures; a derived row (a new deal with no
  seasons in the file) is replaced; a player with no row for that team gets one.
- **Departed players.** See "Players who left a team".

A game-day rebuild passes `--max-age-hours 20` and reuses the published copy, so the pages
are read once a day. A page that fails to load or parse keeps its last good copy, named in
`errors`; the health check reports the age of the oldest page.

## Out for season

No free feed says an injury ends a season, so `rosters.season_outlook` splits reserve-list
money two ways:

- **Roster codes** (automatic): R48/R49 (designated for return) means coming back; a player
  who goes back to IR or PUP after a return window without being activated is out for the
  season by league rule.
- **`data/season_outlook_<season>.csv`** (by hand): one row per player reported out for the
  season (`out_for_season`) or confirmed coming back (`returning`), with an optional
  `from_week`, the injury as `note`, a `source` link and the `checked` date. The table wins
  over the roster codes. Rows for players back on the active roster are simply ignored.

Everyone else on a reserve list counts as able to come back. Refresh the table weekly from
injury news (a public IR tracker plus team announcements; never OverTheCap or Spotrac).

## Layout

| Module | Job |
| --- | --- |
| `sources.py` | nflverse release URLs, download with local cache |
| `teams.py` | team abbreviations, nicknames and colors from nflverse `teams_colors_logos` |
| `positions.py` | the 13 position groups, 3 units, raw-label normalization and the hand-maintained override table |
| `contracts.py` | explode the contracts file's `season_history` into one cap row per player per season; derive year-one cap for this season's rookie deals |
| `estimates.py` | minimum-salary estimates for rostered players with no contract row |
| `proration.py` | each player's current stint on a team from the weekly rosters (on the squad, on the 53, on reserve), and the 18-week proration of a season's pay from a given week |
| `crosswalk.py` | player id crosswalk (gsis, otc, espn, pfr, sleeper), plus name matching for contracts without a `gsis_id` |
| `rosters.py` | weekly roster status + injury report + schedule -> `player_week_status` with the active / inactive / questionable flag and the absence type (this week, long-term, or out for the season); resolves Questionable once a game is final; projects rosters to the coming week |
| `depth.py` | starters from the daily nflverse (ESPN) depth chart: top of each slot on offense, defense, K, P and LS; a player out keeps the role he had before he went out |
| `rollup.py` | team -> unit -> position group totals: active, questionable, out this week, out long-term, out for season |
| `data/season_outlook_<season>.csv` | hand-kept table of reserve-list players done for the season (or confirmed coming back), with the injury and a news source; see "Out for season" below |
| `contract_detail.py` | each counted player's contract for the contract sheet: the deal, the season-by-season ledger, contract history, and the figures worked out here (dead money and savings for a release before or after June 1 or a trade, and the signing bonus) |
| `departed.py` | players who left a team this season: their cap rows for the weeks they were there, the cap memory, and estimated dead money for recent releases |
| `summary.py` | one row per team: availability totals, estimates, dead money and cap space |
| `otc.py` | OverTheCap's league cap space page and 32 team cap pages, read daily: the reconciliation reference, dead money charges, the team-page cap numbers laid over the contracts file, and archived team pages for departed players |
| `reconcile.py` | the 1% gate against OverTheCap's team totals, with per-team allowances for known gaps |
| `health.py` | stale-source, reconciliation, drift and reference-age checks after each export |
| `results.py` | what each offense did in each finished game (sacks, QB hits, yards per carry and per target, EPA per dropback) from nflverse's weekly team stats, for the matchup results and scorecard |
| `export.py` | the compact JSON the site reads (current week, week-by-week team history, who was out or questionable in each earlier week, and each earlier week's money per position group for those games' edges), and the synthetic fixture |
| `snapshot.py` | write the week's snapshot to `data/out/` |
| `cli.py` | command-line entry point |
