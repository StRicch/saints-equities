"""Parsers against saved sample responses. No network."""
import json
import os
from datetime import datetime, timezone

import pytest

from equities.jobs import constituents
from equities.markets import BY_ID, yahoo_symbol
from equities.sectors import to_gics
from equities.sources import fred, polymarket, wikipedia, yahoo

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def test_spark_parse_and_series():
    raw = yahoo.parse_spark(json.loads(load("spark_sample.json")))
    assert {"AAPL", "^GSPC", "BP.L", "GBPUSD=X"} <= set(raw)
    from equities.series import Series
    s = Series.from_epochs(raw["^GSPC"]["t"], raw["^GSPC"]["c"], "America/New_York")
    assert len(s) > 200
    assert s.chg1d() is not None and s.ytd() is not None and s.sma(200) is not None


def test_chart_parse_and_traded_value():
    c = yahoo.parse_chart(json.loads(load("chart_bp_l.json")))
    assert c["currency"] == "GBp"
    v = yahoo.avg_traded_value(c)
    assert v is not None and v > 0


def test_fred_csv():
    rows = fred.parse_csv(load("fred_dgs10.csv"))
    assert len(rows) > 200 and rows[-1][0] == "2026-12-03"
    assert fred.parse_csv("observation_date,X\n2026-01-01,.\n2026-01-02,\n2026-01-05,4.1\n") == [("2026-01-05", 4.1)]


def test_treasury_csv():
    rows = fred.parse_treasury_csv(load("treasury_2026.csv"))
    assert set(rows) == {"DGS3MO", "DGS2", "DGS10"}
    assert rows["DGS10"][-1] == ("2026-12-03", 5.08)
    assert rows["DGS2"][0][0] < rows["DGS2"][-1][0]


def test_polymarket_next_meeting():
    events = json.loads(load("polymarket_fomc_events.json"))
    now = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
    ev = polymarket.pick_next_event(events, now)
    assert ev and "December" in ev["title"]
    assert polymarket.meeting_date(ev) == "2026-12-09"
    outs = polymarket.outcomes(ev)
    assert len(outs) == 5 and all(o["token"] for o in outs)
    assert abs(sum(o["prob"] for o in outs) - 1) < 0.1
    hist = json.loads(load("polymarket_prices_history.json"))["history"]
    assert polymarket.price_at(hist, hist[0]["t"] + 10) is not None


@pytest.mark.parametrize("mid,fixture,lo,hi,probe", [
    ("US", "wiki_sp500.json", 495, 510, "BRK-B"),
    ("UK", "wiki_ftse100.json", 98, 102, "AZN.L"),
    ("EU", "wiki_eurostoxx50.json", 49, 51, "ADS.DE"),
    ("DE", "wiki_dax.json", 40, 40, "ADS.DE"),
    ("FR", "wiki_cac40.json", 40, 40, "AI.PA"),
    ("HK", "wiki_hangseng.json", 75, 100, "0005.HK"),
    ("AU", "wiki_asx50.json", 48, 52, "BHP.AX"),
    ("JP", "wiki_nikkei225.json", 220, 226, "7203.T"),
])
def test_constituent_lists(mid, fixture, lo, hi, probe):
    wt = wikipedia.wikitext_of(json.loads(load(fixture)))
    lst = constituents.parse_market(BY_ID[mid], wt)
    assert lo <= len(lst) <= hi, len(lst)
    syms = {t["sym"] for t in lst}
    assert probe in syms
    assert all(t["name"] and t["sector"] for t in lst)
    other = sum(t["sector"] == "Other" for t in lst)
    if mid == "US":
        assert other == 0, [t for t in lst if t["sector"] == "Other"][:5]
    if mid in ("EU", "AU", "UK", "DE", "FR"):
        assert other <= 0.2 * len(lst), [t for t in lst if t["sector"] == "Other"][:5]


def test_yahoo_symbols():
    assert yahoo_symbol("US", "BRK.B") == "BRK-B"
    assert yahoo_symbol("UK", "BT.A") == "BT-A.L"
    assert yahoo_symbol("UK", "RR.") == "RR.L"
    assert yahoo_symbol("HK", "5") == "0005.HK"
    assert yahoo_symbol("AU", "BHP") == "BHP.AX"
    assert yahoo_symbol("JP", "543A") == "543A.T"


def test_sectors():
    assert to_gics("Information Technology") == "Information Technology"
    assert to_gics("Banks") == "Financials"
    assert to_gics("Gas, Water and Multi-utilities") == "Utilities"
    assert to_gics("Life & Health Insurance") == "Financials"
    assert to_gics("Pharmaceuticals, Biotechnology and Marijuana Producers") == "Health Care"
    assert to_gics("Industrial Metals and Mining") == "Materials"
    assert to_gics("Oil, Gas and Coal") == "Energy"
    assert to_gics("Electric machinery") == "Information Technology"
    assert to_gics("Commerce & Industry") == "Other"
    assert to_gics(None) == "Other"


def test_name_hints():
    from equities.sectors import sector_for
    assert sector_for("Commerce & Industry", "Tencent Holdings Limited") == "Communication Services"
    assert sector_for("Commerce & Industry", "BYD Electronics") == "Information Technology"
    assert sector_for("Finance", "HSBC") == "Financials"
    assert sector_for("Commerce & Industry", "Unknown Co") == "Other"
