"""Monthly: constituent lists for every heatmap market, from Wikipedia.

Each market is parsed on its own. If a page fails or parses to too few names, that market
keeps its cached list from the data branch (cache/constituents.json).
"""
from __future__ import annotations

from ..common import Ctx, Errors, read_json
from ..markets import MARKETS, yahoo_symbol
from ..sectors import sector_for
from ..sources import wikipedia

NAME = "constituents"
FILE = ("cache", "constituents.json")
SOURCES = ["Wikipedia"]


def parse_market(m: dict, wikitext: str) -> list[dict]:
    if m["id"] == "JP":
        recs = wikipedia.nikkei_records(wikitext)
    else:
        recs = wikipedia.table_records(wikitext, m["header"], m["sym"], m["nm"], m["sec"],
                                       sector_avoid=m.get("avoid"))
    out, seen = [], set()
    for r in recs:
        sym = yahoo_symbol(m["id"], r["raw_sym"])
        if not sym or sym in seen:
            continue
        seen.add(sym)
        out.append({"sym": sym, "name": r["name"] or sym, "sector": sector_for(r["raw_sector"], r["name"])})
    return out


def run(ctx: Ctx, errors: Errors) -> dict:
    prev = (read_json(ctx.path(*FILE)) or {}).get("data") or {}
    prev_markets = prev.get("markets") or {}
    markets = {}
    for m in MARKETS:
        try:
            lst = parse_market(m, wikipedia.fetch_wikitext(ctx, m["page"]))
            if len(lst) < m["min"]:
                raise ValueError(f"only {len(lst)} names parsed (expected at least {m['min']})")
            markets[m["id"]] = lst
        except Exception as e:  # noqa: BLE001 - one market never breaks the others
            errors.add("Wikipedia", f"{m['id']}: {e}; using cached list")
            if prev_markets.get(m["id"]):
                markets[m["id"]] = prev_markets[m["id"]]
    if not markets:
        raise RuntimeError("no constituent list could be parsed or loaded from cache")
    return {"markets": markets, "counts": {k: len(v) for k, v in markets.items()}}
