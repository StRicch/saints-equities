"""Map the sector names each constituent list uses onto the 11 GICS sectors.

The S&P 500, Euro Stoxx 50 and ASX 50 lists already give GICS sectors. The others use
their own schemes (FTSE: ICB sectors, DAX: Prime Standard, Hang Seng: sub-indices,
Nikkei: Nikkei's 36 sectors). Simple keyword rules, checked in order, map them across.
Anything not matched is "Other".
"""
from __future__ import annotations

GICS = [
    "Communication Services", "Consumer Discretionary", "Consumer Staples", "Energy",
    "Financials", "Health Care", "Industrials", "Information Technology", "Materials",
    "Real Estate", "Utilities",
]

# Exact names (lower case) that are GICS sectors or their common aliases.
ALIASES = {g.lower(): g for g in GICS}
ALIASES.update({
    "healthcare": "Health Care", "technology": "Information Technology", "it": "Information Technology",
    "financial services": "Financials", "finance": "Financials", "basic materials": "Materials",
    "consumer defensive": "Consumer Staples", "consumer cyclical": "Consumer Discretionary",
    "telecommunication services": "Communication Services", "properties": "Real Estate",
    "communications": "Communication Services", "utility": "Utilities",
})

# (keywords, sector), first match wins. Order matters: e.g. "gas utilities" must hit
# Utilities before "gas" could hit Energy; "life & health insurance" is Financials.
RULES: list[tuple[tuple[str, ...], str]] = [
    (("utilit", "electricity", "electric power", "gas, water", "water", "multi-util"), "Utilities"),
    (("real estate", "reit", "propert"), "Real Estate"),
    (("bank", "insur", "financ", "invest", "brokerage", "securities", "credit", "capital market",
      "exchange", "asset manag"), "Financials"),
    (("food", "beverage", "tobacco", "staple", "grocery", "personal care", "household products",
      "consumer goods", "fishery", "agricultur", "hypermarket", "brewer", "drink"), "Consumer Staples"),
    (("pharma", "health", "biotech", "medical", "drug", "life science"), "Health Care"),
    (("oil", "coal", "energy", "petroleum"), "Energy"),
    (("software", "technolog", "semiconductor", "electronic", "computer", "it services",
      "electric machinery", "precision"), "Information Technology"),
    (("telecom", "communication", "media", "entertainment", "internet", "broadcast", "publishing",
      "interactive"), "Communication Services"),
    (("chemical", "metal", "mining", "material", "steel", "paper", "pulp", "glass", "gold", "iron",
      "packaging", "ceramic"), "Materials"),
    (("retail", "apparel", "auto", "luxury", "travel", "leisure", "hotel", "textile", "home construction",
      "housebuild", "restaurant", "consumer services", "rubber", "gaming", "casino", "consumer products"),
     "Consumer Discretionary"),
    (("aerospace", "defen", "industrial", "machinery", "construction", "engineering", "transport",
      "airline", "air ", "railway", "shipbuild", "logistic", "trading compan", "distribution",
      "support services", "business services", "marine", "trucking", "warehous", "conglomerate",
      "railway/bus"), "Industrials"),
]


def to_gics(name: str | None) -> str:
    if not name:
        return "Other"
    n = name.strip().lower()
    if n in ALIASES:
        return ALIASES[n]
    n2 = n + " "
    for words, sector in RULES:
        if any(w in n2 for w in words):
            return sector
    return "Other"
