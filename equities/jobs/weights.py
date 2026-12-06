"""Daily: tile weights `w` = 20-day average traded value (close x volume) in USD.

One Yahoo chart call per constituent (heavy, so once a day). A symbol that fails keeps its
previous weight. Currencies are converted with Yahoo FX closes ("GBP=X" = GBP per USD).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from ..common import Ctx, Errors, FetchError, iso, read_json, sig3
from ..sources import yahoo
from . import constituents

NAME = "weights"
FILE = ("cache", "weights.json")
SOURCES = ["Yahoo Finance"]
WORKERS = 4


def fx_per_usd(ctx: Ctx, currencies: set[str], errors: Errors) -> dict[str, float]:
    """Units of each currency per 1 USD. GBp (pence) = GBP x 100."""
    need = sorted({c.upper() for c in currencies if c and c.upper() != "USD"})
    syms = [f"{c}=X" for c in need]
    ser = yahoo.spark_series(ctx, syms, "1mo", tz="Europe/London", errors=errors) if syms else {}
    rates = {"USD": 1.0}
    for c in need:
        s = ser.get(f"{c}=X")
        if s and s.last:
            rates[c] = s.last
    if "GBP" in rates:
        rates["GBp"] = rates["GBP"] * 100
    return rates


def run(ctx: Ctx, errors: Errors) -> dict:
    cons = ((read_json(ctx.path(*constituents.FILE)) or {}).get("data") or {}).get("markets") or {}
    if not cons:
        raise RuntimeError("no constituent lists yet")
    prev = ((read_json(ctx.path(*FILE)) or {}).get("data") or {}).get("symbols") or {}
    syms = list(dict.fromkeys(t["sym"] for lst in cons.values() for t in lst))
    local: dict[str, tuple[float, str]] = {}
    failed = 0

    def one(s: str):
        try:
            c = yahoo.chart(ctx, s, "1mo", pause=False)
            ctx.sleep(yahoo.PAUSE_S)  # each worker pauses between its calls
            v = yahoo.avg_traded_value(c) if c else None
            if v is not None and c.get("currency"):
                return s, (v, c["currency"])
        except (FetchError, ValueError):
            pass
        return s, None

    # A few workers in parallel keep the daily job to a couple of minutes.
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for s, res in pool.map(one, syms):
            if res is None:
                failed += 1
            else:
                local[s] = res
    rates = fx_per_usd(ctx, {cur for _, cur in local.values()}, errors)
    out = {}
    for s in syms:
        if s in local:
            v, cur = local[s]
            rate = rates.get(cur) or rates.get(cur.upper())
            if rate:
                out[s] = {"w": sig3(v / rate), "currency": cur, "asof": iso(ctx.now)}
                continue
            errors.add("Yahoo Finance", f"no FX rate for {cur}")
        if s in prev:
            out[s] = prev[s]  # keep yesterday's weight
    if failed:
        errors.add("Yahoo chart", f"{failed} of {len(syms)} symbols had no volume data; kept previous weights where known")
    if not out:
        raise RuntimeError("no weights computed")
    return {"symbols": out, "fx_per_usd": {k: round(v, 6) for k, v in rates.items()}, "n": len(out)}
