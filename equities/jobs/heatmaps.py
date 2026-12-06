"""Every run: one treemap per market. Prices from Yahoo spark, weights from the daily job."""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from ..common import Ctx, Errors, iso, read_json, rnd, rnd_price
from ..markets import MARKETS
from ..series import bar_asof
from ..sources import yahoo
from . import constituents, weights

NAME = "heatmaps"
FILE = ("heatmaps.json",)
SOURCES = ["Yahoo Finance", "Wikipedia"]
WEIGHT_BASIS = "20-day average traded value in USD (close × volume), refreshed daily; 1 when unknown"


def is_open(m: dict, now: datetime) -> bool:
    """Weekday and inside the regular session, local time. Holidays and lunch breaks ignored."""
    local = now.astimezone(ZoneInfo(m["tz"]))
    if local.weekday() >= 5:
        return False
    o = time(*(int(x) for x in m["open"].split(":")))
    c = time(*(int(x) for x in m["close"].split(":")))
    return o <= local.time() < c


def run(ctx: Ctx, errors: Errors) -> dict:
    cons = ((read_json(ctx.path(*constituents.FILE)) or {}).get("data") or {}).get("markets") or {}
    if not cons:
        raise RuntimeError("no constituent lists yet")
    w = ((read_json(ctx.path(*weights.FILE)) or {}).get("data") or {}).get("symbols") or {}
    out = []
    for m in MARKETS:
        lst = cons.get(m["id"]) or []
        if not lst:
            errors.add("Wikipedia", f"{m['id']}: no constituent list")
            continue
        try:
            rng = "1y" if m["id"] == "US" else "3mo"  # US 1y is shared with pulse breadth
            ser = yahoo.spark_series(ctx, [t["sym"] for t in lst] + [m["index_sym"]], rng, tz=m["tz"], errors=errors)
            if m.get("top"):  # Nikkei is price-weighted: its top names by weight are the highest-priced
                lst = sorted(lst, key=lambda t: -(ser[t["sym"]].last if t["sym"] in ser else 0))[: m["top"]]
            tiles = []
            missing = 0
            for t in lst:
                s = ser.get(t["sym"])
                if s is None:
                    missing += 1
                tiles.append({
                    "sym": t["sym"], "name": t["name"], "sector": t["sector"] or "Other",
                    "w": (w.get(t["sym"]) or {}).get("w") or 1,
                    "price": rnd_price(s.last) if s else None,
                    "chg1d": rnd(s.chg1d()) if s else None,
                    "chg1w": rnd(s.chg1w()) if s else None,
                    "chg1m": rnd(s.chg1m()) if s else None,
                })
            if missing:
                errors.add("Yahoo spark", f"{m['id']}: no prices for {missing} of {len(lst)} symbols")
            tiles.sort(key=lambda t: -(t["w"] or 0))
            idx = ser.get(m["index_sym"])
            last_dates = [ser[t["sym"]].last_date for t in lst if t["sym"] in ser]
            asof = bar_asof(max(last_dates) if last_dates else (idx.last_date if idx else None), m["tz"], m["close"], ctx.now)
            out.append({
                "id": m["id"], "name": m["name"], "index": m["index"], "index_sym": m["index_sym"], "tz": m["tz"],
                "session": {"open": m["open"], "close": m["close"]}, "is_open": is_open(m, ctx.now),
                "currency": m["currency"],
                "index_chg1d": rnd(idx.chg1d()) if idx else None,
                "tiles": tiles,
                "asof": iso(asof),
            })
        except Exception as e:  # noqa: BLE001 - one market never breaks the others
            errors.add("Yahoo spark", f"{m['id']}: {e}")
    if not out:
        raise RuntimeError("no market could be built")
    return {"markets": out, "weight_basis": WEIGHT_BASIS}


def history(data: dict, ctx: Ctx) -> None:
    return None  # heatmaps keep no history (the prices are in pulse/regime history)
