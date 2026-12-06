"""Polymarket (public APIs, no key): odds for the next Fed (FOMC) decision.

* gamma API: the "fomc" series lists one event per meeting ("Fed Decision in December?"),
  each with one yes/no market per outcome (No change, 25 bps decrease, ...).
* CLOB prices-history: each outcome's price over the last week, for the change vs a week ago.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..common import Ctx, Errors, FetchError, http_get, iso, parse_iso, rnd

GAMMA = "https://gamma-api.polymarket.com/events"
CLOB_HISTORY = "https://clob.polymarket.com/prices-history"
SRC_GAMMA = "Polymarket gamma"
SRC_CLOB = "Polymarket CLOB"
TITLE_RE = re.compile(r"^\s*fed decision in \w+\??\s*$", re.I)


def _list(v):
    """Gamma returns some arrays as JSON strings."""
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return []
    return v or []


def pick_next_event(events: list[dict], now: datetime) -> dict | None:
    """The open 'Fed decision in <month>?' event whose end date is soonest in the future."""
    best = None
    for e in events or []:
        if e.get("closed") or not TITLE_RE.match(e.get("title") or ""):
            continue
        end = parse_iso(e.get("endDate"))
        if end is None or end <= now:
            continue
        if best is None or end < parse_iso(best["endDate"]):
            best = e
    return best


def meeting_date(event: dict) -> str | None:
    """Decision day: the event ends at 23:59 New York time on the decision day."""
    end = parse_iso(event.get("endDate"))
    if end is None:
        return None
    return end.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def outcomes(event: dict) -> list[dict]:
    """[{label, prob, token, one_week_change}] sorted by Polymarket's own order (cuts to hikes)."""
    rows = []
    for m in event.get("markets") or []:
        if m.get("closed"):
            continue
        prices = _list(m.get("outcomePrices"))
        tokens = _list(m.get("clobTokenIds"))
        try:
            prob = float(prices[0])
        except (IndexError, TypeError, ValueError):
            prob = None
        try:
            order = float(m.get("groupItemThreshold") or 0)
        except ValueError:
            order = 0
        rows.append({
            "label": m.get("groupItemTitle") or m.get("question"),
            "prob": prob,
            "token": tokens[0] if tokens else None,
            "one_week_change": m.get("oneWeekPriceChange"),
            "_order": order,
        })
    rows.sort(key=lambda r: r["_order"])
    for r in rows:
        r.pop("_order")
    return rows


def price_at(history: list[dict], ts: float) -> float | None:
    """The first price at or after ts (the history covers about the last week)."""
    pts = sorted((h for h in history or [] if "t" in h and "p" in h), key=lambda h: h["t"])
    if not pts:
        return None
    for h in pts:
        if h["t"] >= ts:
            # only trust it if it is within a day of the time asked for
            return float(h["p"]) if h["t"] - ts < 86400 else None
    return None


def fed_odds(ctx: Ctx, errors: Errors) -> dict | None:
    r = http_get(ctx, GAMMA, SRC_GAMMA, params={"series_slug": "fomc", "closed": "false", "limit": 50})
    ev = pick_next_event(r.json(), ctx.now)
    if ev is None:
        errors.add("Polymarket", "no open 'Fed decision in ...?' market found")
        return None
    week_ago = (ctx.now - timedelta(days=7)).timestamp()
    out = []
    for o in outcomes(ev):
        before = None
        if o["token"]:
            try:
                h = http_get(ctx, CLOB_HISTORY, SRC_CLOB,
                             params={"market": o["token"], "interval": "1w", "fidelity": 60})
                before = price_at(h.json().get("history"), week_ago)
            except (FetchError, ValueError) as e:
                errors.add("Polymarket", f"price history for {o['label']}: {e}")
        if before is None and o["prob"] is not None and o["one_week_change"] is not None:
            before = o["prob"] - float(o["one_week_change"])  # gamma's own 1-week change
        prob = rnd(o["prob"], 4)
        before = rnd(before, 4)
        out.append({
            "label": o["label"],
            "prob": prob,
            "prob_1w_ago": before,
            "chg_1w": rnd(prob - before, 4) if prob is not None and before is not None else None,
        })
    return {
        "title": ev.get("title"),
        "meeting": meeting_date(ev),
        "outcomes": out,
        "src": "Polymarket",
        "asof": iso(ctx.now),
    }
