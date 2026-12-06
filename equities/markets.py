"""The heatmap markets: index, sessions, and how to read each constituent list."""
from __future__ import annotations

import re

MARKETS = [
    {"id": "US", "name": "United States", "index": "S&P 500", "index_sym": "^GSPC", "tz": "America/New_York",
     "open": "09:30", "close": "16:00", "currency": "USD", "page": "List_of_S&P_500_companies",
     "header": r"symbol", "sym": [r"symbol", r"ticker"], "nm": [r"security", r"company"], "sec": [r"sector"],
     "avoid": r"sub", "min": 450},
    {"id": "UK", "name": "United Kingdom", "index": "FTSE 100", "index_sym": "^FTSE", "tz": "Europe/London",
     "open": "08:00", "close": "16:30", "currency": "GBp", "page": "FTSE_100_Index",
     "header": r"ticker|epic", "sym": [r"ticker", r"epic"], "nm": [r"company"], "sec": [r"sector", r"industry"],
     "avoid": r"sub", "min": 90},
    {"id": "EU", "name": "Euro area", "index": "Euro Stoxx 50", "index_sym": "^STOXX50E", "tz": "Europe/Berlin",
     "open": "09:00", "close": "17:30", "currency": "EUR", "page": "EURO_STOXX_50",
     "header": r"ticker", "sym": [r"ticker"], "nm": [r"^name$", r"company"], "sec": [r"sector", r"industry"],
     "avoid": r"sub", "min": 45},
    {"id": "DE", "name": "Germany", "index": "DAX 40", "index_sym": "^GDAXI", "tz": "Europe/Berlin",
     "open": "09:00", "close": "17:30", "currency": "EUR", "page": "DAX",
     "header": r"ticker", "sym": [r"ticker", r"symbol"], "nm": [r"company", r"name"], "sec": [r"sector", r"industry"],
     "avoid": r"sub", "min": 36},
    {"id": "FR", "name": "France", "index": "CAC 40", "index_sym": "^FCHI", "tz": "Europe/Paris",
     "open": "09:00", "close": "17:30", "currency": "EUR", "page": "CAC_40",
     "header": r"ticker", "sym": [r"ticker", r"symbol"], "nm": [r"company", r"name"], "sec": [r"^sector", r"sector"],
     "avoid": r"sub", "min": 36},
    {"id": "JP", "name": "Japan", "index": "Nikkei 225 top 100 by weight", "index_sym": "^N225", "tz": "Asia/Tokyo",
     "open": "09:00", "close": "15:30", "currency": "JPY", "page": "Nikkei_225", "min": 200, "top": 100},
    {"id": "HK", "name": "Hong Kong", "index": "Hang Seng", "index_sym": "^HSI", "tz": "Asia/Hong_Kong",
     "open": "09:30", "close": "16:00", "currency": "HKD", "page": "Hang_Seng_Index",
     "header": r"ticker", "sym": [r"ticker", r"code"], "nm": [r"name", r"company"], "sec": [r"sub-index", r"sector", r"industry"],
     "avoid": None, "min": 70},
    {"id": "AU", "name": "Australia", "index": "ASX 50", "index_sym": "^AFLI", "tz": "Australia/Sydney",
     "open": "10:00", "close": "16:00", "currency": "AUD", "page": "S&P/ASX_50",
     "header": r"symbol|code|ticker", "sym": [r"symbol", r"code", r"ticker"], "nm": [r"company", r"name"],
     "sec": [r"^sector$", r"sector"], "avoid": r"sub", "min": 45},
]

BY_ID = {m["id"]: m for m in MARKETS}


def yahoo_symbol(market_id: str, raw: str) -> str | None:
    """Turn a list's ticker into a Yahoo symbol."""
    s = (raw or "").strip().upper().replace(" ", "")
    if not s:
        return None
    if market_id == "US":
        return s.replace(".", "-")                       # BRK.B -> BRK-B
    if market_id == "UK":
        s = s.rstrip(".").replace(".", "-")             # RR. -> RR, BT.A -> BT-A
        return s + ".L"
    if market_id in ("EU", "DE", "FR"):
        if "." in s:
            return s                                     # lists give ADS.DE, MT.AS ...
        return s + {"DE": ".DE", "FR": ".PA"}.get(market_id, "")
    if market_id == "JP":
        return s + ".T"
    if market_id == "HK":
        digits = re.sub(r"\D", "", s)
        return f"{int(digits):04d}.HK" if digits else None
    if market_id == "AU":
        return s.split(".")[0] + ".AX"
    return s
