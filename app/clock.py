"""The clock, as something the code is handed instead of something it looks up.

A service that calls datetime.now() itself cannot be tested without waiting for
real time to pass, or patching the library. Here the service gets a Clock, so a
test can give it a fake that says whatever date it needs.
"""

from datetime import UTC, date, datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...

    def today(self) -> date: ...


class SystemClock:
    """The real clock. "Today" is the date in UTC (see docs/decisions/0006)."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    def today(self) -> date:
        return self.now().date()
