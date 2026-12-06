"""FRED (Federal Reserve Bank of St. Louis), official and public. The fredgraph CSV needs no key."""
from __future__ import annotations

from datetime import date, timedelta

from ..common import Ctx, http_get

URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
SOURCE = "FRED"


def parse_csv(text: str) -> list[tuple[str, float]]:
    """observation_date,SERIES rows -> [(YYYY-MM-DD, value)]. Blank or '.' means no value."""
    out = []
    for line in text.strip().splitlines()[1:]:
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        d, v = parts[0].strip(), parts[1].strip()
        if not v or v == ".":
            continue
        try:
            out.append((d, float(v)))
        except ValueError:
            continue
    return out


def series(ctx: Ctx, series_id: str, years: int = 6) -> list[tuple[str, float]]:
    """Memoised per run. Raises FetchError on failure."""
    memo = ctx.cache.setdefault("fred", {})
    if series_id not in memo:
        start = (ctx.now.date() - timedelta(days=365 * years)).isoformat()
        r = http_get(ctx, URL, SOURCE, params={"id": series_id, "cosd": start}, timeout=30)
        rows = parse_csv(r.text)
        if not rows:
            raise ValueError(f"FRED {series_id}: no observations")
        memo[series_id] = rows
    return memo[series_id]


def value_on_or_before(rows: list[tuple[str, float]], d: str) -> float | None:
    best = None
    for rd, v in rows:
        if rd <= d:
            best = v
        else:
            break
    return best


def days_back(d: str, days: int) -> str:
    return (date.fromisoformat(d) - timedelta(days=days)).isoformat()
