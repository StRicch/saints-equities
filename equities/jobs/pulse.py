"""Every run: Equities -> Pulse. Indices, 2y/10y, sectors, S&P 500 breadth, Fed odds and
'what matters' sentences written by fixed rules (no AI).

Each section is built on its own; a failing section becomes null and is listed in `errors`.
"""
from __future__ import annotations

from ..common import Ctx, Errors, iso, read_json, rnd, rnd_price
from ..series import Series, bar_asof
from ..sources import fred, polymarket, yahoo
from . import constituents

NAME = "pulse"
FILE = ("pulse.json",)
SOURCES = ["Yahoo Finance", "FRED", "US Treasury", "Polymarket", "Wikipedia"]

INDICES = [
    ("^GSPC", "S&P 500"), ("^NDX", "Nasdaq 100"), ("^DJI", "Dow"), ("^RUT", "Russell 2000"),
    ("^VIX", "VIX"), ("DX-Y.NYB", "US Dollar Index"), ("CL=F", "WTI oil"), ("GC=F", "Gold"),
]
SECTORS = [
    ("XLK", "Technology"), ("XLF", "Financials"), ("XLV", "Health Care"), ("XLY", "Consumer Discretionary"),
    ("XLP", "Consumer Staples"), ("XLE", "Energy"), ("XLI", "Industrials"), ("XLB", "Materials"),
    ("XLU", "Utilities"), ("XLRE", "Real Estate"), ("XLC", "Communication Services"),
]
RATES = [("DGS2", "US 2-year"), ("DGS10", "US 10-year")]
NY = "America/New_York"


def indices(ctx: Ctx, errors: Errors) -> list[dict]:
    ser = yahoo.spark_series(ctx, [s for s, _ in INDICES], "1y", tz=NY, errors=errors)
    out = []
    for sym, name in INDICES:
        s = ser.get(sym)
        if s is None:
            errors.add("Yahoo spark", f"no data for {sym}")
        close = "17:00" if sym in ("CL=F", "GC=F", "DX-Y.NYB") else "16:00"
        out.append({
            "sym": sym, "name": name,
            "price": rnd_price(s.last) if s else None,
            "chg1d": rnd(s.chg1d()) if s else None,
            "chg1w": rnd(s.chg1w()) if s else None,
            "chg1m": rnd(s.chg1m()) if s else None,
            "ytd": rnd(s.ytd()) if s else None,
            "spark": [rnd_price(x) for x in s.tail(30)] if s else [],
            "src": "Yahoo",
            "asof": iso(bar_asof(s.last_date, NY, close, ctx.now)) if s else None,
        })
    return out


def rates(ctx: Ctx, errors: Errors) -> list[dict]:
    out = []
    for sid, name in RATES:
        try:
            rows, src = fred.yields(ctx, sid, errors)
            d, v = rows[-1]
            prev = rows[-2][1] if len(rows) > 1 else None
            wk = fred.value_on_or_before(rows, fred.days_back(d, 7))
            out.append({
                "id": sid, "name": name, "value": v,
                "chg1d_bp": round((v - prev) * 100) if prev is not None else None,
                "chg1w_bp": round((v - wk) * 100) if wk is not None else None,
                "src": src, "asof": d,
            })
        except Exception as e:  # noqa: BLE001
            errors.add("FRED", f"{sid}: {e}")
            out.append({"id": sid, "name": name, "value": None, "chg1d_bp": None, "chg1w_bp": None,
                        "src": "FRED", "asof": None})
    return out


def sectors(ctx: Ctx, errors: Errors) -> list[dict]:
    ser = yahoo.spark_series(ctx, [s for s, _ in SECTORS], "1y", tz=NY, errors=errors)
    out = []
    for sym, name in SECTORS:
        s = ser.get(sym)
        out.append({"sym": sym, "name": name,
                    "chg1d": rnd(s.chg1d()) if s else None,
                    "chg1w": rnd(s.chg1w()) if s else None,
                    "chg1m": rnd(s.chg1m()) if s else None})
    return out


def compute_breadth(series: list[Series]) -> dict:
    """Advancers/decliners on the day, % above the 50/200-day averages, 52-week highs/lows."""
    adv = dec = unch = a50 = n50 = a200 = n200 = hi = lo = 0
    for s in series:
        c = s.chg1d()
        if c is not None:
            if c > 0:
                adv += 1
            elif c < 0:
                dec += 1
            else:
                unch += 1
        m50, m200 = s.sma(50), s.sma(200)
        if m50 is not None:
            n50 += 1
            a50 += s.last > m50
        if m200 is not None:
            n200 += 1
            a200 += s.last > m200
        hi += bool(s.is_high())
        lo += bool(s.is_low())
    return {
        "universe": "S&P 500", "n": len(series), "adv": adv, "dec": dec, "unch": unch,
        "pct_above_50d": rnd(100.0 * a50 / n50, 1) if n50 else None,
        "pct_above_200d": rnd(100.0 * a200 / n200, 1) if n200 else None,
        "new_highs_52w": hi, "new_lows_52w": lo,
    }


def breadth(ctx: Ctx, errors: Errors) -> dict | None:
    cons = ((read_json(ctx.path(*constituents.FILE)) or {}).get("data") or {}).get("markets") or {}
    us = cons.get("US") or []
    if not us:
        errors.add("Wikipedia", "no S&P 500 list for breadth")
        return None
    ser = yahoo.spark_series(ctx, [t["sym"] for t in us], "1y", tz=NY, errors=errors)
    if len(ser) < 0.8 * len(us):
        errors.add("Yahoo spark", f"breadth from {len(ser)} of {len(us)} S&P 500 stocks")
    if not ser:
        return None
    b = compute_breadth(list(ser.values()))
    last = max(s.last_date for s in ser.values())
    b["asof"] = iso(bar_asof(last, NY, "16:00", ctx.now))
    return b


# --------------------------------------------------------------------------- what matters

def _signed(x: float, nd: int = 1) -> str:
    return f"{'+' if x >= 0 else '−'}{abs(x):.{nd}f}"


def what_matters(d: dict) -> list[str]:
    """At most 5 short sentences, by fixed rules in priority order:
    1. S&P 500 day move, with breadth if known.
    2. Leading and lagging sector on the day.
    3. VIX: >= 25 elevated, a jump of 10%+ on the day, or <= 14 calm.
    4. US 10-year yield moved 5 bp or more on the day (else 2-year).
    5. Fed odds: the most likely outcome and its change this week.
    6. Breadth extremes: under 40% of stocks above their 200-day, or new lows beat new highs.
    7. Oil or the dollar moved 2% or more on the day.
    """
    out: list[str] = []
    idx = {i["sym"]: i for i in d.get("indices") or []}
    spx = idx.get("^GSPC") or {}
    b = d.get("breadth") or {}
    if spx.get("chg1d") is not None:
        c = spx["chg1d"]
        word = "up" if c > 0 else "down" if c < 0 else "flat"
        move = f" {abs(c):.1f}%" if c else ""
        if b.get("adv") is not None:
            tone = "positive" if b["adv"] > b["dec"] else "negative" if b["adv"] < b["dec"] else "mixed"
            out.append(f"S&P 500 {word}{move} with breadth {tone}: {b['adv']} up, {b['dec']} down.")
        else:
            out.append(f"S&P 500 {word}{move}.")
    secs = [s for s in d.get("sectors") or [] if s.get("chg1d") is not None]
    if len(secs) >= 2:
        secs.sort(key=lambda s: s["chg1d"])
        lo, hi = secs[0], secs[-1]
        out.append(f"{hi['name']} led sectors ({_signed(hi['chg1d'])}%); {lo['name']} lagged ({_signed(lo['chg1d'])}%).")
    vix = idx.get("^VIX") or {}
    if vix.get("price") is not None:
        v, c = vix["price"], vix.get("chg1d")
        if v >= 25:
            out.append(f"VIX at {v:.1f}: stress is elevated.")
        elif c is not None and c >= 10:
            out.append(f"VIX jumped {c:.0f}% to {v:.1f}.")
        elif v <= 14:
            out.append(f"VIX at {v:.1f}: markets are calm.")
    r = {x["id"]: x for x in d.get("rates") or []}
    for sid in ("DGS10", "DGS2"):
        x = r.get(sid) or {}
        if x.get("chg1d_bp") is not None and abs(x["chg1d_bp"]) >= 5:
            out.append(f"{x['name']} yield {'up' if x['chg1d_bp'] > 0 else 'down'} {abs(x['chg1d_bp'])} bp to {x['value']:.2f}%.")
            break
    fed = d.get("fed") or {}
    outs = [o for o in fed.get("outcomes") or [] if o.get("prob") is not None]
    if outs:
        top = max(outs, key=lambda o: o["prob"])
        wk = f" ({_signed(top['chg_1w'] * 100, 0)} pts this week)" if top.get("chg_1w") is not None else ""
        out.append(f"Polymarket: {top['prob'] * 100:.0f}% chance of {top['label'].lower()} at the {fed.get('meeting')} Fed meeting{wk}.")
    if b.get("pct_above_200d") is not None and b["pct_above_200d"] < 40:
        out.append(f"Only {b['pct_above_200d']:.0f}% of S&P 500 stocks are above their 200-day average.")
    elif b.get("new_lows_52w") is not None and b["new_lows_52w"] > b.get("new_highs_52w", 0) and b["new_lows_52w"] >= 10:
        out.append(f"New 52-week lows ({b['new_lows_52w']}) outnumber new highs ({b['new_highs_52w']}).")
    for sym, label in (("CL=F", "Oil"), ("DX-Y.NYB", "The dollar index")):
        x = idx.get(sym) or {}
        if x.get("chg1d") is not None and abs(x["chg1d"]) >= 2:
            out.append(f"{label} {'up' if x['chg1d'] > 0 else 'down'} {abs(x['chg1d']):.1f}% on the day.")
    return out[:5]


def run(ctx: Ctx, errors: Errors) -> dict:
    data: dict = {}
    for key, fn, src in (("indices", indices, "Yahoo spark"), ("rates", rates, "FRED"),
                         ("sectors", sectors, "Yahoo spark"), ("breadth", breadth, "Yahoo spark")):
        try:
            data[key] = fn(ctx, errors)
        except Exception as e:  # noqa: BLE001
            errors.add(src, f"{key}: {e}")
            data[key] = None
    try:
        data["fed"] = polymarket.fed_odds(ctx, errors)
    except Exception as e:  # noqa: BLE001
        errors.add("Polymarket", str(e))
        data["fed"] = None
    data["what_matters"] = what_matters(data)
    if not any(i.get("price") is not None for i in data.get("indices") or []):
        raise RuntimeError("no index prices")
    return data


def history(data: dict, ctx: Ctx) -> dict:
    idx = {i["sym"]: i.get("price") for i in data.get("indices") or []}
    b = data.get("breadth") or {}
    return {
        "t": iso(ctx.now),
        "indices": idx,
        "vix": idx.get("^VIX"),
        "breadth": {k: b.get(k) for k in ("n", "adv", "dec", "unch", "pct_above_50d", "pct_above_200d",
                                         "new_highs_52w", "new_lows_52w")} if b else None,
    }
