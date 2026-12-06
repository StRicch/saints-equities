"""FRED (Federal Reserve Bank of St. Louis), official and public. The fredgraph CSV needs no key."""
from __future__ import annotations

from datetime import date, timedelta

from ..common import UA_BOT, Ctx, http_get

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
    if ctx.cache.get("fred_down"):
        # one stalled FRED call per run is enough; don't make every series wait again
        raise RuntimeError(f"FRED unreachable this run ({ctx.cache['fred_down']})")
    if series_id not in memo:
        start = (ctx.now.date() - timedelta(days=365 * years)).isoformat()
        try:
            r = http_get(ctx, URL, SOURCE, params={"id": series_id, "cosd": start}, timeout=20, retries=2,
                         headers={"User-Agent": UA_BOT, "Accept": "text/csv"})
        except Exception as e:
            ctx.cache["fred_down"] = str(e)[:120]
            raise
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


# --------------------------------------------------------------------------- Treasury fallback
# FRED sometimes refuses or stalls requests from cloud runners. The US Treasury's daily par
# yield curve (official, keyless) carries the same constant-maturity yields as DGS3MO/DGS2/DGS10.

TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                "daily-treasury-rates.csv/{year}/all")
TREASURY_COLS = {"DGS3MO": "3 Mo", "DGS2": "2 Yr", "DGS10": "10 Yr"}
TREASURY = "US Treasury"


def parse_treasury_csv(text: str) -> dict[str, list[tuple[str, float]]]:
    """Treasury CSV (MM/DD/YYYY, newest first) -> {series_id: [(YYYY-MM-DD, value)] oldest first}."""
    lines = [l for l in text.strip().splitlines() if l.strip()]
    if not lines:
        return {}
    head = [h.strip().strip('"') for h in lines[0].split(",")]
    idx = {sid: head.index(col) for sid, col in TREASURY_COLS.items() if col in head}
    out: dict[str, list[tuple[str, float]]] = {sid: [] for sid in idx}
    for line in lines[1:]:
        parts = [p.strip().strip('"') for p in line.split(",")]
        try:
            m, d, y = parts[0].split("/")
            ds = f"{y}-{int(m):02d}-{int(d):02d}"
        except ValueError:
            continue
        for sid, i in idx.items():
            try:
                out[sid].append((ds, float(parts[i])))
            except (IndexError, ValueError):
                continue
    return {sid: sorted(v) for sid, v in out.items()}


def treasury(ctx: Ctx, series_id: str) -> list[tuple[str, float]]:
    memo = ctx.cache.setdefault("treasury", None)
    if memo is None:
        merged: dict[str, dict[str, float]] = {}
        for year in (ctx.now.year - 1, ctx.now.year):
            r = http_get(ctx, TREASURY_URL.format(year=year), TREASURY, timeout=30, params={
                "type": "daily_treasury_yield_curve", "field_tdr_date_value": str(year), "page": "",
                "_format": "csv"})
            for sid, rows in parse_treasury_csv(r.text).items():
                merged.setdefault(sid, {}).update(dict(rows))
        memo = {sid: sorted(v.items()) for sid, v in merged.items()}
        ctx.cache["treasury"] = memo
    rows = memo.get(series_id) or []
    if not rows:
        raise ValueError(f"Treasury: no {series_id} data")
    return rows


def yields(ctx: Ctx, series_id: str, errors=None) -> tuple[list[tuple[str, float]], str]:
    """FRED first; for DGS3MO/DGS2/DGS10 fall back to the Treasury. Returns (rows, source name)."""
    try:
        return series(ctx, series_id), SOURCE
    except Exception as e:  # noqa: BLE001
        if series_id not in TREASURY_COLS:
            raise
        if errors is not None:
            errors.add(SOURCE, f"{series_id}: {e}; used US Treasury instead")
        return treasury(ctx, series_id), TREASURY
