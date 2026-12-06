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


# Some lists give no usable sector for big names (Hang Seng's "Commerce & Industry",
# Nikkei's "Services"). For those, a short list of name hints (lower-case substrings).
NAME_HINTS: list[tuple[str, str]] = [
    ("tencent", "Communication Services"), ("netease", "Communication Services"),
    ("kuaishou", "Communication Services"), ("baidu", "Communication Services"),
    ("china mobile", "Communication Services"), ("china unicom", "Communication Services"),
    ("nintendo", "Communication Services"), ("konami", "Communication Services"),
    ("dentsu", "Communication Services"), ("scout24", "Communication Services"),
    ("alibaba health", "Consumer Staples"), ("jd health", "Consumer Staples"),
    ("alibaba", "Consumer Discretionary"), ("meituan", "Consumer Discretionary"), ("jd logistics", "Industrials"),
    ("jd.com", "Consumer Discretionary"), ("trip.com", "Consumer Discretionary"), ("byd electronic", "Information Technology"),
    ("byd", "Consumer Discretionary"), ("li auto", "Consumer Discretionary"), ("geely", "Consumer Discretionary"),
    ("anta", "Consumer Discretionary"), ("li-ning", "Consumer Discretionary"), ("pop mart", "Consumer Discretionary"),
    ("midea", "Consumer Discretionary"), ("haier", "Consumer Discretionary"), ("sands china", "Consumer Discretionary"),
    ("galaxy entertainment", "Consumer Discretionary"), ("shenzhou", "Consumer Discretionary"),
    ("haidilao", "Consumer Discretionary"), ("chow tai fook", "Consumer Discretionary"),
    ("zhongsheng", "Consumer Discretionary"), ("burberry", "Consumer Discretionary"), ("zalando", "Consumer Discretionary"),
    ("oriental land", "Consumer Discretionary"), ("bandai", "Consumer Discretionary"), ("mercari", "Consumer Discretionary"),
    ("techtronic", "Industrials"), ("zto", "Industrials"), ("mtr corp", "Industrials"), ("ck hutchison", "Industrials"),
    ("citic", "Industrials"), ("orient overseas", "Industrials"), ("recruit", "Industrials"), ("secom", "Industrials"),
    ("semiconductor", "Information Technology"), ("xiaomi", "Information Technology"), ("lenovo", "Information Technology"),
    ("sunny optical", "Information Technology"), ("xinyi solar", "Information Technology"),
    ("baycurrent", "Information Technology"), ("nomura research", "Information Technology"),
    ("trend micro", "Information Technology"),
    ("wuxi", "Health Care"), ("cspc", "Health Care"), ("sino biopharm", "Health Care"), ("hansoh", "Health Care"),
    ("sinopharm", "Health Care"),
    ("mengniu", "Consumer Staples"), ("nongfu", "Consumer Staples"), ("china resources beer", "Consumer Staples"),
    ("wh group", "Consumer Staples"), ("hengan", "Consumer Staples"), ("tingyi", "Consumer Staples"),
    ("budweiser", "Consumer Staples"),
    ("cnooc", "Energy"), ("petrochina", "Energy"), ("shenhua", "Energy"), ("sinopec", "Energy"),
    ("zijin", "Materials"), ("hongqiao", "Materials"), ("xinyi glass", "Materials"),
    ("tokyo gas", "Utilities"), ("osaka gas", "Utilities"),
]


def sector_for(raw_sector: str | None, name: str | None) -> str:
    s = to_gics(raw_sector)
    if s != "Other":
        return s
    n = (name or "").lower()
    for hint, sector in NAME_HINTS:
        if hint in n:
            return sector
    return "Other"
