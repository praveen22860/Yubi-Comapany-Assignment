"""Business-day calendars and roll conventions. Holidays are data, never code."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum

from .errors import MarketDataError


class Roll(str, Enum):
    UNADJUSTED = "unadjusted"
    FOLLOWING = "following"
    MODIFIED_FOLLOWING = "modified_following"
    PRECEDING = "preceding"
    MODIFIED_PRECEDING = "modified_preceding"


@dataclass(frozen=True)
class Calendar:
    holidays: frozenset[date] = frozenset()
    weekend: frozenset[int] = frozenset({5, 6})  # Monday == 0

    def __post_init__(self) -> None:
        if len(self.weekend) >= 7:
            raise MarketDataError("calendar has no business days")

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend and d not in self.holidays

    def _walk(self, d: date, step: int) -> date:
        one = timedelta(days=step)
        while not self.is_business_day(d):
            d += one
        return d

    def adjust(self, d: date, roll: Roll) -> date:
        if roll is Roll.UNADJUSTED:
            return d
        forward = roll in (Roll.FOLLOWING, Roll.MODIFIED_FOLLOWING)
        out = self._walk(d, 1 if forward else -1)
        if roll in (Roll.MODIFIED_FOLLOWING, Roll.MODIFIED_PRECEDING) and out.month != d.month:
            out = self._walk(d, -1 if forward else 1)
        return out

    def add_business_days(self, d: date, n: int) -> date:
        step = timedelta(days=1 if n >= 0 else -1)
        remaining = abs(n)
        while remaining:
            d += step
            if self.is_business_day(d):
                remaining -= 1
        return d
