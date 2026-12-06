"""Every run: Equities -> Regime & factors.

Factor ETFs vs SPY, the momentum-crash warning, VIX term structure, the high-yield spread,
the Treasury curve, and a risk-on / risk-off / choppy label from three simple rules.
"""
from __future__ import annotations

from ..common import Ctx, Errors, iso, rnd
from ..series import bar_asof
from ..sources import fred, yahoo

NAME = "regime"
FILE = ("regime.json",)
SOURCES = ["Yahoo Finance", "FRED", "US Treasury"]
NY = "America/New_York"

FACTORS = [
    ("MTUM", "Momentum"), ("QUAL", "Quality"), ("VLUE", "Value"), ("USMV", "Low volatility"),
    ("SPHB", "High beta"), ("IWM", "Small caps"), ("RSP", "Equal weight"), ("IWF", "Growth"),
    ("IWD", "Value (large)"),
]
VIX_SYMS = ["^VIX9D", "^VIX", "^VIX3M", "^VIX6M"]
HISTORY_MAX = 260
MOMENTUM_CRASH_PP = -3.0  # MTUM minus SPY over 1 week at or below this -> warning


def _minus(x: float) -> str:
    return f"{'−' if x < 0 else '+' if x > 0 else ''}{abs(x):.1f}"


def factors(ctx: Ctx, errors: Errors) -> list[dict]:
    ser = yahoo.spark_series(ctx, [s for s, _ in FACTORS] + ["SPY"], "1y", tz=NY, errors=errors)
    spy = ser.get("SPY")
    if spy is None:
        raise RuntimeError("no SPY prices")

    def rel(a, b):
        return rnd(a - b) if a is not None and b is not None else None

    out = []
    for sym, name in FACTORS:
        s = ser.get(sym)
        out.append({
            "sym": sym, "name": name,
            "rel1w": rel(s.chg1w(), spy.chg1w()) if s else None,
            "rel1m": rel(s.chg1m(), spy.chg1m()) if s else None,
            "rel3m": rel(s.chg3m(), spy.chg3m()) if s else None,
        })
    return out


def momentum_crash(fs: list[dict] | None) -> dict:
    m = next((f for f in fs or [] if f["sym"] == "MTUM"), None)
    if not m or m.get("rel1w") is None:
        return {"warning": False, "reason": "MTUM vs SPY not available this run."}
    r = m["rel1w"]
    return {"warning": r <= MOMENTUM_CRASH_PP,
            "reason": f"MTUM vs SPY {_minus(r)}% this week; warning at −3% or worse."}


def vix_term(ctx: Ctx, errors: Errors) -> dict:
    ser = yahoo.spark_series(ctx, VIX_SYMS, "1y", tz=NY, errors=errors)
    v = {s: (ser[s].last if s in ser else None) for s in VIX_SYMS}
    ratio = v["^VIX"] / v["^VIX3M"] if v["^VIX"] and v["^VIX3M"] else None
    last = max((ser[s].last_date for s in ser), default=None)
    return {
        "vix9d": rnd(v["^VIX9D"]), "vix": rnd(v["^VIX"]), "vix3m": rnd(v["^VIX3M"]), "vix6m": rnd(v["^VIX6M"]),
        "ratio_vix_vix3m": rnd(ratio, 3),
        "state": None if ratio is None else ("contango" if ratio < 1 else "backwardation"),
        "asof": iso(bar_asof(last, NY, "16:15", ctx.now)) if last else None,
    }


def credit(ctx: Ctx) -> dict:
    rows = fred.series(ctx, "BAMLH0A0HYM2")
    d, v = rows[-1]
    m1 = fred.value_on_or_before(rows, fred.days_back(d, 30))
    five = [x for dd, x in rows if dd >= fred.days_back(d, 365 * 5)]
    pct = round(100.0 * sum(1 for x in five if x <= v) / len(five)) if five else None
    return {
        "hy_oas": v, "chg_1m": rnd(v - m1) if m1 is not None else None, "pctile_5y": pct,
        "history": [[dd, x] for dd, x in rows[-HISTORY_MAX:]],
        "src": "FRED BAMLH0A0HYM2", "asof": d,
    }


def curve(ctx: Ctx, errors: Errors) -> dict:
    got = [fred.yields(ctx, s, errors) for s in ("DGS3MO", "DGS2", "DGS10")]
    y3m, y2, y10 = (dict(rows) for rows, _ in got)
    src = " / ".join(dict.fromkeys(s for _, s in got))
    common = sorted(set(y2) & set(y10))
    if not common:
        raise RuntimeError("no common 2y/10y dates")
    d = common[-1]
    a3m = y3m.get(d)
    return {
        "y3m": a3m, "y2": y2[d], "y10": y10[d],
        "s2s10_bp": round((y10[d] - y2[d]) * 100),
        "s3m10y_bp": round((y10[d] - a3m) * 100) if a3m is not None else None,
        "history": [[dd, y2[dd], y10[dd]] for dd in common[-HISTORY_MAX:]],
        "src": src, "asof": d,
    }


def score(vt: dict | None, cr: dict | None, spx) -> tuple[int, str, list[str]]:
    """Three rules, each +1 (risk-on), -1 (risk-off) or 0:
    1. VIX term structure: VIX/VIX3M < 0.95 -> +1 (contango); > 1.0 -> -1 (backwardation).
    2. High-yield spread over a month: -0.10 pt or more tighter -> +1; +0.25 pt or more wider -> -1.
    3. S&P 500 trend: above both its 50 and 200-day averages -> +1; below both -> -1.
    Label: score >= 2 risk-on, <= -2 risk-off, otherwise choppy.
    """
    s, reasons = 0, []
    r = (vt or {}).get("ratio_vix_vix3m")
    if r is not None:
        if r < 0.95:
            s += 1
            reasons.append("VIX below its 3-month future (contango)")
        elif r > 1.0:
            s -= 1
            reasons.append("VIX above its 3-month future (backwardation): near-term stress")
        else:
            reasons.append("VIX close to its 3-month future: neutral")
    c = (cr or {}).get("chg_1m")
    if c is not None:
        if c <= -0.10:
            s += 1
            reasons.append("High-yield spread tightening over the month")
        elif c >= 0.25:
            s -= 1
            reasons.append("High-yield spread widening over the month")
        else:
            reasons.append("High-yield spread little changed over the month")
    if spx is not None:
        m50, m200 = spx.sma(50), spx.sma(200)
        if m50 is not None and m200 is not None:
            if spx.last > m50 and spx.last > m200:
                s += 1
                reasons.append("S&P 500 above its 50 and 200-day averages")
            elif spx.last < m50 and spx.last < m200:
                s -= 1
                reasons.append("S&P 500 below its 50 and 200-day averages")
            else:
                reasons.append("S&P 500 between its 50 and 200-day averages")
    label = "risk-on" if s >= 2 else "risk-off" if s <= -2 else "choppy"
    return s, label, reasons


def run(ctx: Ctx, errors: Errors) -> dict:
    data: dict = {}
    for key, fn, src in (("factors", lambda: factors(ctx, errors), "Yahoo spark"),
                         ("vix_term", lambda: vix_term(ctx, errors), "Yahoo spark"),
                         ("credit", lambda: credit(ctx), "FRED"),
                         ("curve", lambda: curve(ctx, errors), "FRED")):
        try:
            data[key] = fn()
        except Exception as e:  # noqa: BLE001
            errors.add(src, f"{key}: {e}")
            data[key] = None
    data["momentum_crash"] = momentum_crash(data["factors"])
    spx = yahoo.spark_series(ctx, ["^GSPC"], "1y", tz=NY, errors=errors).get("^GSPC")
    s, label, reasons = score(data["vix_term"], data["credit"], spx)
    data["label"], data["score"], data["reasons"] = label, s, reasons
    if all(data[k] is None for k in ("factors", "vix_term", "credit", "curve")):
        raise RuntimeError("every regime input failed")
    order = ["factors", "momentum_crash", "vix_term", "credit", "curve", "label", "score", "reasons"]
    return {k: data[k] for k in order}


def history(data: dict, ctx: Ctx) -> dict:
    return {
        "t": iso(ctx.now), "label": data.get("label"), "score": data.get("score"),
        "vix_ratio": (data.get("vix_term") or {}).get("ratio_vix_vix3m"),
        "hy_oas": (data.get("credit") or {}).get("hy_oas"),
        "s2s10_bp": (data.get("curve") or {}).get("s2s10_bp"),
    }
