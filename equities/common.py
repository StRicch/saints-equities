"""Shared plumbing: HTTP with retries, the JSON envelope, history files and the health recorder.

Every job gets a Ctx. The Ctx carries the data folder, the run's clock, the health
recorder and small per-run caches so two jobs never fetch the same thing twice.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

import requests

SCHEMA = 1
STALE_AFTER_MIN = 90

# Yahoo wants a browser-like User-Agent. Wikipedia asks bots to describe themselves
# (no email address here on purpose: the repo URL identifies us).
UA_BROWSER = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
UA_BOT = "SaintsEquitiesBot/1.0 (+https://github.com/StRicch/saints-equities)"


class FetchError(Exception):
    """A request that still failed after its retries."""


# --------------------------------------------------------------------------- time

def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# --------------------------------------------------------------------------- health

@dataclass
class SourceStat:
    calls: int = 0
    failed: int = 0
    error: str | None = None
    last_success: str | None = None


class Health:
    """Counts calls and failures per source, and records each job's result."""

    def __init__(self) -> None:
        self.sources: dict[str, SourceStat] = {}
        self.jobs: list[dict[str, Any]] = []

    def record(self, source: str, ok: bool, error: str | None = None) -> None:
        st = self.sources.setdefault(source, SourceStat())
        st.calls += 1
        if ok:
            st.last_success = iso(now_utc())
        else:
            st.failed += 1
            st.error = (error or "failed")[:300]

    def job(self, name: str, ok: bool, seconds: float, error: str | None) -> None:
        self.jobs.append({"name": name, "ok": ok, "seconds": round(seconds, 1), "error": error})


# --------------------------------------------------------------------------- errors

class Errors:
    """Problems in a job that did not stop its file being written (envelope `errors`)."""

    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []

    def add(self, source: str, message: str) -> None:
        item = {"source": source, "message": str(message)[:300]}
        if item not in self.items:
            self.items.append(item)

    def __bool__(self) -> bool:
        return bool(self.items)


# --------------------------------------------------------------------------- context

@dataclass
class Ctx:
    data_dir: str
    now: datetime = field(default_factory=now_utc)
    health: Health = field(default_factory=Health)
    session: requests.Session | None = None
    cache: dict[str, Any] = field(default_factory=dict)  # per-run memo, shared by jobs
    sleep: Any = time.sleep  # tests replace this so they never wait

    def path(self, *parts: str) -> str:
        return os.path.join(self.data_dir, *parts)

    def http(self) -> requests.Session:
        if self.session is None:
            self.session = requests.Session()
        return self.session


def http_get(
    ctx: Ctx,
    url: str,
    source: str,
    params: dict | None = None,
    headers: dict | None = None,
    timeout: float = 20,
    retries: int = 3,
    backoff: float = 2.0,
) -> requests.Response:
    """GET with retries on network errors, 429 and 5xx. Records one call per request in health.

    Raises FetchError when every attempt failed. 4xx other than 429 is not retried.
    """
    last = "unknown error"
    hdrs = {"User-Agent": UA_BROWSER, "Accept": "*/*"}
    hdrs.update(headers or {})
    for attempt in range(retries):
        try:
            r = ctx.http().get(url, params=params, headers=hdrs, timeout=timeout)
            if r.status_code == 200:
                ctx.health.record(source, True)
                return r
            last = f"HTTP {r.status_code}"
            if r.status_code != 429 and r.status_code < 500:
                break
        except requests.RequestException as e:  # timeouts, resets, DNS
            last = type(e).__name__ + ": " + str(e)[:150]
        if attempt < retries - 1:
            ctx.sleep(backoff * (attempt + 1))
    ctx.health.record(source, False, last)
    raise FetchError(f"{source}: {last}")


# --------------------------------------------------------------------------- files

def read_json(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(tmp, path)


def envelope(
    data: Any,
    source: list[str],
    errors: list[dict] | None = None,
    last_updated: datetime | None = None,
    stale_after_min: int = STALE_AFTER_MIN,
) -> dict:
    return {
        "schema": SCHEMA,
        "last_updated": iso(last_updated or now_utc()),
        "source": list(source),
        "stale_after_min": stale_after_min,
        "errors": list(errors or []),
        "data": data,
    }


def append_history(ctx: Ctx, name: str, snapshot: dict) -> str:
    """Append one compact JSON line to history/<name>-YYYY-MM.jsonl. Kept forever."""
    path = ctx.path("history", f"{name}-{ctx.now:%Y-%m}.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
    return path


# --------------------------------------------------------------------------- numbers

def rnd(x: float | None, nd: int = 2) -> float | None:
    """Round, keeping None (missing stays null, never 0) and dropping NaN/inf."""
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if x != x or x in (float("inf"), float("-inf")):
        return None
    return round(x, nd)


def rnd_price(x: float | None) -> float | None:
    if x is None:
        return None
    ax = abs(x)
    return rnd(x, 2 if ax >= 10 else 4 if ax >= 0.01 else 6)


def sig3(x: float | None) -> float | None:
    """Three significant figures, e.g. 15234567890 -> 1.52e10 (used for tile weights)."""
    if x is None or x != x:
        return None
    return float(f"{x:.3g}")


def date_str(d: date) -> str:
    return d.strftime("%Y-%m-%d")
