"""Yahoo Finance (unofficial, keyless).

Only two public endpoints are used, both without sign-in:
  * spark  - daily closes for up to 20 symbols per call (all prices)
  * chart  - one symbol with volume and currency (daily weights job only)
The signed-in endpoints (v7 quote, quoteSummary, cookie/crumb) are deliberately not used.
"""
from __future__ import annotations

from ..common import Ctx, Errors, FetchError, http_get
from ..series import Series

HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]
SPARK_MAX = 20
PAUSE_S = 0.3
RANGE_RANK = {"5d": 0, "1mo": 1, "3mo": 2, "6mo": 3, "1y": 4, "2y": 5}

SPARK = "Yahoo spark"
CHART = "Yahoo chart"


def _get(ctx: Ctx, path: str, params: dict, source: str):
    """Try query1, then query2 if query1 refuses (Yahoo sometimes throttles one host)."""
    err: Exception | None = None
    for host in HOSTS:
        try:
            return http_get(ctx, host + path, source, params=params, timeout=20, retries=2)
        except FetchError as e:
            err = e
    raise err  # type: ignore[misc]


def parse_spark(js: dict) -> dict[str, dict]:
    """Spark answers {SYM: {timestamp: [...], close: [...], ...}}. Older shape:
    {spark: {result: [{symbol, response: [chart-like]}]}}. Returns {SYM: {t, c}}."""
    out: dict[str, dict] = {}
    if not isinstance(js, dict):
        return out
    if "spark" in js and isinstance(js["spark"], dict):
        for item in js["spark"].get("result") or []:
            resp = (item.get("response") or [{}])[0]
            q = ((resp.get("indicators") or {}).get("quote") or [{}])[0]
            if resp.get("timestamp"):
                out[item.get("symbol")] = {"t": resp["timestamp"], "c": q.get("close") or []}
        return out
    for sym, o in js.items():
        if isinstance(o, dict) and o.get("timestamp") and o.get("close") is not None:
            out[sym] = {"t": o["timestamp"], "c": o["close"]}
    return out


def spark(ctx: Ctx, symbols: list[str], rng: str = "1y", errors: Errors | None = None) -> dict[str, dict]:
    """Raw {t, c} per symbol. Memoised per run: a symbol already fetched over an equal or
    longer range is not fetched again. Symbols Yahoo doesn't know are simply missing."""
    memo: dict[str, tuple[str, dict]] = ctx.cache.setdefault("spark", {})
    want = []
    for s in dict.fromkeys(symbols):
        have = memo.get(s)
        if have is None or RANGE_RANK[have[0]] < RANGE_RANK[rng]:
            want.append(s)
    failed_batches = 0
    for i in range(0, len(want), SPARK_MAX):
        batch = want[i : i + SPARK_MAX]
        if ctx.cache.get("spark_calls"):
            ctx.sleep(PAUSE_S)
        ctx.cache["spark_calls"] = ctx.cache.get("spark_calls", 0) + 1
        try:
            r = _get(ctx, "/v8/finance/spark", {"symbols": ",".join(batch), "range": rng, "interval": "1d"}, SPARK)
            for sym, v in parse_spark(r.json()).items():
                memo[sym] = (rng, v)
        except (FetchError, ValueError) as e:
            failed_batches += 1
            if errors is not None:
                errors.add(SPARK, f"batch {', '.join(batch[:3])}...: {e}")
    return {s: memo[s][1] for s in symbols if s in memo}


def spark_series(ctx: Ctx, symbols: list[str], rng: str = "1y", tz: str = "America/New_York",
                 errors: Errors | None = None) -> dict[str, Series]:
    raw = spark(ctx, symbols, rng, errors)
    out = {}
    for s, v in raw.items():
        ser = Series.from_epochs(v["t"], v["c"], tz)
        if len(ser):
            out[s] = ser
    return out


def parse_chart(js: dict) -> dict | None:
    """Return {currency, tz, t, close, volume} from a v8 chart response, or None."""
    try:
        res = js["chart"]["result"][0]
    except (KeyError, IndexError, TypeError):
        return None
    meta = res.get("meta") or {}
    q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    return {
        "currency": meta.get("currency"),
        "tz": meta.get("exchangeTimezoneName"),
        "t": res.get("timestamp") or [],
        "close": q.get("close") or [],
        "volume": q.get("volume") or [],
    }


def chart(ctx: Ctx, symbol: str, rng: str = "1mo", pause: bool = True) -> dict | None:
    if pause and ctx.cache.get("chart_calls"):
        ctx.sleep(PAUSE_S)
    ctx.cache["chart_calls"] = ctx.cache.get("chart_calls", 0) + 1
    r = _get(ctx, f"/v8/finance/chart/{symbol}", {"range": rng, "interval": "1d"}, CHART)
    return parse_chart(r.json())


def avg_traded_value(c: dict, n: int = 20) -> float | None:
    """Average close x volume over the last n days with both values present (local currency)."""
    vals = []
    for close, vol in zip(c.get("close") or [], c.get("volume") or []):
        if close is None or vol is None or vol <= 0 or close <= 0:
            continue
        vals.append(float(close) * float(vol))
    vals = vals[-n:]
    if not vals:
        return None
    return sum(vals) / len(vals)
