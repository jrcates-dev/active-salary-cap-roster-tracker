def test_a_missed_game_day_emails_the_day_after_then_warns():
    from datetime import date

    from captracker.health import evaluate

    fresh = {"roster_week": 12, "injury_week": 12}
    base = dict(week=12, freshness=fresh, reconcile_report=None, totals={}, previous=None)
    sunday = date(2026, 11, 29)
    [monday] = evaluate(**base, today=date(2026, 11, 30), missed_gameday=sunday)
    assert monday.level == "error" and monday.title == "No game-day run on Sun Nov 29"
    [thursday] = evaluate(**base, today=date(2026, 12, 3), missed_gameday=sunday)
    assert thursday.level == "warning"
    assert evaluate(**base, today=date(2026, 11, 30)) == []
