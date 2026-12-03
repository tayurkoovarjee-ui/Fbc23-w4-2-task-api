from datetime import UTC, datetime

from app.clock import SystemClock


def test_the_system_clock_gives_a_timezone_aware_now_and_todays_date_in_utc():
    before = datetime.now(UTC)
    clock = SystemClock()
    now, today = clock.now(), clock.today()
    after = datetime.now(UTC)

    assert now.tzinfo is not None
    # Compared with a window around the call, so the test cannot fail at midnight.
    assert before.date() <= today <= after.date()
