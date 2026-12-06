"""Daily close series and the changes computed from them.

A Series is a list of (date, close) sorted by date with one point per local trading day.
Changes over 1 week / 1 month / 3 months are calendar based (close on or before the
date that far back), which works the same across markets with different holidays.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


class Series:
    def __init__(self, points: list[tuple[date, float]]):
        self.points = points
        self.dates = [d for d, _ in points]
        self.closes = [c for _, c in points]

    @classmethod
    def from_epochs(cls, timestamps, closes, tz: str = "America/New_York") -> "Series":
        """Build from Yahoo epoch timestamps. Drops nulls and keeps the last point per local date
        (Yahoo sometimes adds a live point with the same date as the latest daily bar)."""
        z = ZoneInfo(tz)
        by_day: dict[date, float] = {}
        for t, c in zip(timestamps or [], closes or []):
            if t is None or c is None:
                continue
            try:
                c = float(c)
            except (TypeError, ValueError):
                continue
            if c != c or c <= 0:
                continue
            d = datetime.fromtimestamp(int(t), tz=timezone.utc).astimezone(z).date()
            by_day[d] = c
        return cls(sorted(by_day.items()))

    def __len__(self) -> int:
        return len(self.points)

    @property
    def last(self) -> float | None:
        return self.closes[-1] if self.closes else None

    @property
    def last_date(self) -> date | None:
        return self.dates[-1] if self.dates else None

    def close_on_or_before(self, d: date) -> float | None:
        i = bisect_right(self.dates, d)
        return self.closes[i - 1] if i > 0 else None

    def chg1d(self) -> float | None:
        if len(self.closes) < 2:
            return None
        return pct(self.closes[-1], self.closes[-2])

    def chg_days(self, days: int) -> float | None:
        """% change from the close on or before (last date - days) to the last close."""
        if not self.points:
            return None
        ref_date = self.last_date - timedelta(days=days)
        if ref_date < self.dates[0]:
            return None
        return pct(self.last, self.close_on_or_before(ref_date))

    def chg1w(self) -> float | None:
        return self.chg_days(7)

    def chg1m(self) -> float | None:
        return self.chg_days(30)

    def chg3m(self) -> float | None:
        return self.chg_days(91)

    def ytd(self) -> float | None:
        if not self.points:
            return None
        ref = self.close_on_or_before(date(self.last_date.year - 1, 12, 31))
        return pct(self.last, ref)

    def sma(self, n: int) -> float | None:
        if len(self.closes) < n:
            return None
        return sum(self.closes[-n:]) / n

    def tail(self, n: int) -> list[float]:
        return self.closes[-n:]

    def is_high(self, days: int = 365) -> bool | None:
        """Is the last close the highest close of the past `days` calendar days?"""
        w = self._window(days)
        return None if w is None else self.last >= max(w)

    def is_low(self, days: int = 365) -> bool | None:
        w = self._window(days)
        return None if w is None else self.last <= min(w)

    def _window(self, days: int) -> list[float] | None:
        if len(self.points) < 200:  # not enough history to call it a 52-week extreme
            return None
        start = self.last_date - timedelta(days=days)
        return [c for d, c in self.points if d >= start]


def pct(now: float | None, then: float | None) -> float | None:
    if now is None or then is None or then == 0:
        return None
    return (now / then - 1.0) * 100.0


def bar_asof(last_date: date | None, tz: str, close_hhmm: str, now: datetime) -> datetime | None:
    """When was the last close true? The session close of the bar's date, or now if that
    close is still in the future (the market is open and the bar is live)."""
    if last_date is None:
        return None
    hh, mm = (int(x) for x in close_hhmm.split(":"))
    close_dt = datetime.combine(last_date, time(hh, mm), tzinfo=ZoneInfo(tz))
    return min(close_dt, now)
