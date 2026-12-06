"""The whole run against a fake network: contract shapes, failure isolation, history, health."""
import json
import math
import os
from datetime import datetime, timezone

import pytest

from equities import run as runner
from equities.common import Ctx, read_json
from equities.jobs import pulse, regime

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
WIKI = {
    "List_of_S&P_500_companies": "wiki_sp500.json", "FTSE_100_Index": "wiki_ftse100.json",
    "EURO_STOXX_50": "wiki_eurostoxx50.json", "DAX": "wiki_dax.json", "CAC_40": "wiki_cac40.json",
    "Hang_Seng_Index": "wiki_hangseng.json", "S&P/ASX_50": "wiki_asx50.json", "Nikkei_225": "wiki_nikkei225.json",
}
DAY0 = 1765204200  # a weekday 14:30 UTC


def fix(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


class Resp:
    def __init__(self, status=200, text="", js=None):
        self.status_code = status
        self.text = text if js is None else json.dumps(js)
        self._js = js

    def json(self):
        return self._js if self._js is not None else json.loads(self.text)


def series_for(sym, n=260):
    h = sum(ord(c) for c in sym)
    base = 20 + h % 500
    ts = [DAY0 + i * 86400 for i in range(n)]
    closes = [round(base * (1 + 0.1 * math.sin((i + h) / 15.0) + 0.0005 * i), 4) for i in range(n)]
    return ts, closes


class FakeNet:
    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        params = params or {}
        self.calls.append(url)
        for f in self.fail:
            if f in url:
                return Resp(503, "down")
        if "/v8/finance/spark" in url:
            syms = params["symbols"].split(",")
            assert len(syms) <= 20
            out = {}
            for s in syms:
                ts, c = series_for(s)
                out[s] = {"timestamp": ts, "close": c, "symbol": s}
            return Resp(js=out)
        if "/v8/finance/chart/" in url:
            sym = url.rsplit("/", 1)[1]
            ts, c = series_for(sym, 22)
            cur = "GBp" if sym.endswith(".L") else "JPY" if sym.endswith(".T") else "USD"
            return Resp(js={"chart": {"result": [{"meta": {"currency": cur, "exchangeTimezoneName": "UTC"},
                                                  "timestamp": ts,
                                                  "indicators": {"quote": [{"close": c, "volume": [1000] * 22}]}}]}})
        if "fredgraph" in url:
            return Resp(text=fix("fred_hy.csv") if params["id"] == "BAMLH0A0HYM2" else fix("fred_dgs10.csv"))
        if "home.treasury.gov" in url:
            return Resp(text=fix("treasury_2026.csv"))
        if "gamma-api.polymarket.com" in url:
            return Resp(text=fix("polymarket_fomc_events.json"))
        if "prices-history" in url:
            return Resp(text=fix("polymarket_prices_history.json"))
        if "wikipedia.org" in url:
            return Resp(text=fix(WIKI[params["page"]]))
        return Resp(404, "")


def make_ctx(tmp_path, net):
    ctx = Ctx(data_dir=str(tmp_path), session=net, sleep=lambda s: None)
    ctx.now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)
    return ctx


def run_all(ctx, monkeypatch):
    monkeypatch.setattr(runner, "Ctx", lambda data_dir: ctx)
    assert runner.main(["--data-dir", ctx.data_dir, "--force-all"]) == 0


def env_ok(obj):
    assert set(obj) == {"schema", "last_updated", "source", "stale_after_min", "errors", "data"}
    assert obj["schema"] == 1 and obj["stale_after_min"] == 90 and obj["last_updated"].endswith("Z")


def test_full_run_matches_contract(tmp_path, monkeypatch):
    ctx = make_ctx(tmp_path, FakeNet())
    run_all(ctx, monkeypatch)
    p = read_json(tmp_path / "pulse.json")
    env_ok(p)
    d = p["data"]
    assert [i["sym"] for i in d["indices"]][:5] == ["^GSPC", "^NDX", "^DJI", "^RUT", "^VIX"]
    assert len(d["indices"][0]["spark"]) == 30
    assert len(d["sectors"]) == 11
    b = d["breadth"]
    assert b["n"] > 490 and b["adv"] + b["dec"] + b["unch"] == b["n"]
    assert d["fed"]["meeting"] == "2026-12-09" and d["fed"]["outcomes"]
    assert 1 <= len(d["what_matters"]) <= 5
    assert [r["id"] for r in d["rates"]] == ["DGS2", "DGS10"]

    r = read_json(tmp_path / "regime.json")
    env_ok(r)
    rd = r["data"]
    assert len(rd["factors"]) == 9 and rd["label"] in ("risk-on", "risk-off", "choppy")
    assert -3 <= rd["score"] <= 3 and rd["reasons"]
    assert len(rd["credit"]["history"]) <= 260 and len(rd["curve"]["history"]) <= 260
    assert rd["vix_term"]["state"] in ("contango", "backwardation")

    h = read_json(tmp_path / "heatmaps.json")
    env_ok(h)
    ms = {m["id"]: m for m in h["data"]["markets"]}
    assert set(ms) == {"US", "UK", "EU", "DE", "FR", "JP", "HK", "AU"}
    assert len(ms["JP"]["tiles"]) == 100
    for m in ms.values():
        assert m["tiles"] and all(t["price"] is not None for t in m["tiles"])
        assert all(t["w"] != 1 for t in m["tiles"])  # weights job ran first

    hl = read_json(tmp_path / "health.json")
    env_ok(hl)
    assert {j["name"] for j in hl["data"]["jobs"]} == {"constituents", "weights", "heatmaps", "pulse", "regime"}
    assert all(j["ok"] for j in hl["data"]["jobs"])
    assert os.path.exists(tmp_path / "history" / "pulse-2026-12.jsonl")
    assert os.path.exists(tmp_path / "history" / "regime-2026-12.jsonl")


def test_one_source_failing_does_not_break_others(tmp_path, monkeypatch):
    ctx = make_ctx(tmp_path, FakeNet(fail=["fredgraph"]))
    run_all(ctx, monkeypatch)
    p = read_json(tmp_path / "pulse.json")
    assert p["data"]["indices"][0]["price"] is not None
    # 2y/10y fall back to the US Treasury; the HY spread has no fallback
    assert p["data"]["rates"][0]["value"] is not None and p["data"]["rates"][0]["src"] == "US Treasury"
    assert any(e["source"] == "FRED" for e in p["errors"])
    g = read_json(tmp_path / "regime.json")["data"]
    assert g["credit"] is None and g["curve"]["src"] == "US Treasury"
    hl = read_json(tmp_path / "health.json")["data"]
    fr = next(s for s in hl["sources"] if s["name"] == "FRED")
    assert fr["ok"] is False and fr["failed"] > 0


def test_failed_job_keeps_previous_file(tmp_path, monkeypatch):
    ctx = make_ctx(tmp_path, FakeNet())
    run_all(ctx, monkeypatch)
    before = read_json(tmp_path / "regime.json")

    def boom(ctx, errors):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(regime, "run", boom)
    ctx2 = make_ctx(tmp_path, FakeNet())
    run_all(ctx2, monkeypatch)
    after = read_json(tmp_path / "regime.json")
    assert after["data"] == before["data"] and after["last_updated"] == before["last_updated"]
    assert "kaboom" in after["errors"][0]["message"]
    jobs = {j["name"]: j for j in read_json(tmp_path / "health.json")["data"]["jobs"]}
    assert jobs["regime"]["ok"] is False and jobs["pulse"]["ok"] is True
    assert jobs["regime"]["last_success"] is not None


@pytest.mark.parametrize("utc,skip", [
    ("2026-12-07T13:30:00", True),    # winter: 13:30 UK, before 14:30
    ("2026-12-07T14:31:00", False),   # 14:30 UK
    ("2026-12-07T21:30:00", True),    # 21:30 UK, after 21:00
    ("2026-07-06T13:30:00", False),   # summer: 14:30 BST
    ("2026-07-06T20:30:00", True),    # 21:30 BST
    ("2026-12-07T13:05:00", False),   # on-the-hour slot always runs
])
def test_half_hour_skip(utc, skip):
    now = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc)
    assert runner.should_skip("schedule", runner.HALF_HOUR_CRON, now) is skip
    assert runner.should_skip("workflow_dispatch", "", now) is False


def test_what_matters_rules():
    d = {"indices": [{"sym": "^GSPC", "chg1d": 0.42}, {"sym": "^VIX", "price": 27.0, "chg1d": 3}],
         "breadth": {"adv": 310, "dec": 185, "pct_above_200d": 35.0},
         "sectors": [{"name": "Energy", "chg1d": 1.2}, {"name": "Utilities", "chg1d": -0.8}],
         "rates": [{"id": "DGS10", "name": "US 10-year", "value": 4.3, "chg1d_bp": 7}],
         "fed": {"meeting": "2026-12-09", "outcomes": [{"label": "No change", "prob": 0.8, "chg_1w": 0.05}]}}
    out = pulse.what_matters(d)
    assert out[0] == "S&P 500 up 0.4% with breadth positive: 310 up, 185 down."
    assert len(out) == 5


def test_regime_score_and_momentum_crash():
    s, label, reasons = regime.score({"ratio_vix_vix3m": 0.9}, {"chg_1m": -0.2}, None)
    assert (s, label) == (2, "risk-on") and len(reasons) == 2
    s, label, _ = regime.score({"ratio_vix_vix3m": 1.1}, {"chg_1m": 0.3}, None)
    assert (s, label) == (-2, "risk-off")
    assert regime.momentum_crash([{"sym": "MTUM", "rel1w": -3.0}])["warning"] is True
    assert regime.momentum_crash([{"sym": "MTUM", "rel1w": -0.8}])["warning"] is False
