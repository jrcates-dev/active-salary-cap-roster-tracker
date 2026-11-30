# Reference data

The reconciliation reference, the dead money table and each team's cap space can come
from OverTheCap's public pages, read by the daily run (`captracker otc`, `otc.py`) when
the repository variable `OTC_READ` is `on`. It is off until OverTheCap gives written
consent, since its terms bar systematic retrieval. The pages read are the
league cap space page (overthecap.com/salary-cap-space) and each team's cap page
(overthecap.com/salary-cap/<team>). The read is published with the site as
`data/otc.json`, and a page that fails keeps the last good copy.

The two CSVs here are the fallback for a run with no OverTheCap read at all (the
`otc` step failed and nothing was published, or `OTC_READ` is not `on`). They are typed
in by hand; while the read is off, refresh them by hand as before.

`otc_team_totals_<season>.csv` holds the 32 published OverTheCap team figures, with the
date they were read in `as_of`.

The gate fails the daily run only while the reference is fresh (7 days or newer, set by
`REFERENCE_FRESH_DAYS`) and a team is more than 1% off with no roster move since
`as_of` to explain it. Trades, cuts and new contracts after `as_of` move a team's total
here and on OverTheCap alike, so once a team has made a $1M+ roster move, or the file
is older than 7 days, its gap is reported as "moved since the reference" (a warning,
with the moves) instead of failing the run. Refreshing the file re-arms the gate for
every team; the push that commits it runs the check at once.

With the daily read the reference is always a day old or newer, so a team more than 1%
off with no $1M+ move since the reference week fails the run.

`known_gaps_<season>.csv` lists teams whose gap against the reference is understood; they
pass within their own allowance. Review it when a gap closes or a new one is explained.

Base salary cap for 2026: $301,200,000.

Columns: `cap_space`, `active_cap_spending` and `dead_money` are whole dollars.

The league table and a team's own page can be cached at different times. When a team
page is newer (its cap space differs and its rosters add up to a different active total),
use the team page's figures for that team and say so in `source`, so the totals match
the dead money rows read from the same page.

`otc_dead_money_<season>.csv` lists the charges behind each team's dead money, one
row per charge, read by hand from the Dead Money table on each OverTheCap team page
(overthecap.com/salary-cap/<team>). OverTheCap itemizes charges of $100K and up, so a
team's rows sum to a little under its `dead_money` total; the site shows the rest as
one "smaller charges" line. A player can appear twice (two separate charges).
`position` is OverTheCap's code, matched from the nflverse contracts file.
`players` is the count OTC shows for the active cap.
