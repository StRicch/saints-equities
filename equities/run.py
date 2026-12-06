"""Run the jobs that are due, each isolated so one failure never stops the rest.

    python -m equities.run --data-dir pub/data/equities [--force-all] [--only pulse,regime]
    python -m equities.run --decide      # prints skip=true|false (for the workflow)

Schedules (see .github/workflows/equities.yml):
  * every 30 min 13:00-21:30 UTC on weekdays; the :30 runs are skipped outside 14:30-21:00
    UK time (this allows for BST), so they only add runs during US hours.
  * hourly at :00 otherwise, weekends included.
  * daily at 05:30 UTC: the heavy weights job.
Constituents run on the first run of each month, or whenever their file is missing.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from .common import Ctx, Errors, append_history, envelope, iso, now_utc, parse_iso, read_json, write_json
from .jobs import constituents, heatmaps, pulse, regime, weights

HALF_HOUR_CRON = "0,30 13-21 * * 1-5"
DAILY_CRON = "30 5 * * *"
UK = ZoneInfo("Europe/London")

# Order matters: lists before weights before heatmaps; heatmaps fetch the S&P 500 once and
# pulse's breadth reuses it from the per-run cache.
JOBS = [constituents, weights, heatmaps, pulse, regime]


def in_us_hours_uk(t: datetime) -> bool:
    """14:30-21:00 UK time on a weekday."""
    local = t.astimezone(UK)
    return local.weekday() < 5 and dtime(14, 30) <= local.time() <= dtime(21, 0)


def should_skip(event: str, schedule: str, now: datetime) -> bool:
    """Skip a half-hour run outside US hours. Runs start late, never early, so the slot is
    the half hour the start time falls in."""
    if event != "schedule" or schedule.strip() != HALF_HOUR_CRON:
        return False
    slot = now.replace(minute=0 if now.minute < 30 else 30, second=0, microsecond=0)
    if slot.minute == 0:
        return False  # on-the-hour runs are the hourly cadence
    return not in_us_hours_uk(slot)


def is_due(job, ctx: Ctx, force: bool, schedule: str) -> bool:
    if force:
        return True
    if job is constituents:
        prev = read_json(ctx.path(*constituents.FILE))
        last = parse_iso((prev or {}).get("last_updated"))
        return last is None or (last.year, last.month) != (ctx.now.year, ctx.now.month)
    if job is weights:
        prev = read_json(ctx.path(*weights.FILE))
        last = parse_iso((prev or {}).get("last_updated"))
        return last is None or schedule.strip() == DAILY_CRON or ctx.now - last > timedelta(hours=26)
    return True


def run_job(job, ctx: Ctx) -> tuple[bool, str | None]:
    path = ctx.path(*job.FILE)
    errors = Errors()
    t0 = time.monotonic()
    try:
        data = job.run(ctx, errors)
        write_json(path, envelope(data, job.SOURCES, errors.items, last_updated=now_utc()))
        hist = getattr(job, "history", None)
        snap = hist(data, ctx) if hist else None
        if snap:
            append_history(ctx, job.NAME, snap)
        ctx.health.job(job.NAME, True, time.monotonic() - t0, None)
        return True, None
    except Exception as e:  # noqa: BLE001 - the whole point: never stop the other jobs
        msg = f"{type(e).__name__}: {e}"[:300]
        traceback.print_exc()
        prev = read_json(path)
        if isinstance(prev, dict) and "data" in prev:
            # keep the previous data and its last_updated (so the app shows it as stale)
            prev["errors"] = [{"source": "pipeline", "message": f"{job.NAME} failed this run, showing previous data: {msg}"}]
            write_json(path, prev)
        else:
            out = envelope(None, job.SOURCES, [{"source": "pipeline", "message": f"{job.NAME} failed: {msg}"}])
            out["last_updated"] = None
            write_json(path, out)
        ctx.health.job(job.NAME, False, time.monotonic() - t0, msg)
        return False, msg


def write_health(ctx: Ctx, started: datetime, ran: set[str]) -> None:
    path = ctx.path("health.json")
    prev = ((read_json(path) or {}).get("data")) or {}
    prev_jobs = {j["name"]: j for j in prev.get("jobs") or []}
    prev_src = {s["name"]: s for s in prev.get("sources") or []}
    finished = now_utc()
    jobs = []
    this = {j["name"]: j for j in ctx.health.jobs}
    for job in JOBS:
        if job.NAME in this:
            j = dict(this[job.NAME])
            j["last_success"] = iso(finished) if j["ok"] else (prev_jobs.get(job.NAME) or {}).get("last_success")
            jobs.append(j)
        elif job.NAME in prev_jobs:
            jobs.append(prev_jobs[job.NAME])  # not due this run: last result stands
    sources = []
    names = list(dict.fromkeys(list(ctx.health.sources) + list(prev_src)))
    for name in names:
        st = ctx.health.sources.get(name)
        if st is None:
            sources.append(prev_src[name])
            continue
        sources.append({
            "name": name, "ok": st.failed == 0, "calls": st.calls, "failed": st.failed,
            "last_success": st.last_success or (prev_src.get(name) or {}).get("last_success"),
            "error": st.error,
        })
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo = os.environ.get("GITHUB_REPOSITORY", "StRicch/saints-equities")
    run_id = os.environ.get("GITHUB_RUN_ID")
    data = {
        "run": {
            "started": iso(started), "finished": iso(finished),
            "trigger": os.environ.get("GITHUB_EVENT_NAME", "manual"),
            "run_url": f"{server}/{repo}/actions/runs/{run_id}" if run_id else None,
        },
        "jobs": jobs,
        "sources": sources,
    }
    errs = [{"source": "pipeline", "message": f"{j['name']}: {j['error']}"} for j in ctx.health.jobs if not j["ok"]]
    write_json(path, envelope(data, ["GitHub Actions"], errs, last_updated=finished))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="pub/data/equities")
    ap.add_argument("--force-all", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--decide", action="store_true")
    a = ap.parse_args(argv)
    event = os.environ.get("GITHUB_EVENT_NAME", "manual")
    schedule = os.environ.get("CRON_SCHEDULE", "")
    force = a.force_all or os.environ.get("FORCE_ALL", "").lower() == "true"

    if a.decide:
        skip = should_skip(event, schedule, now_utc())
        print(f"skip={'true' if skip else 'false'}")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write(f"skip={'true' if skip else 'false'}\n")
        return 0

    ctx = Ctx(data_dir=a.data_dir)
    os.makedirs(ctx.data_dir, exist_ok=True)
    started = now_utc()
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    ran = set()
    for job in JOBS:
        if only and job.NAME not in only:
            continue
        if not is_due(job, ctx, force or bool(only), schedule):
            print(f"[{job.NAME}] not due")
            continue
        t0 = time.monotonic()
        ok, err = run_job(job, ctx)
        ran.add(job.NAME)
        print(f"[{job.NAME}] {'ok' if ok else 'FAILED: ' + str(err)} in {time.monotonic() - t0:.1f}s")
    write_health(ctx, started, ran)
    for name, st in ctx.health.sources.items():
        print(f"  source {name}: {st.calls} calls, {st.failed} failed{(' - ' + st.error) if st.error else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
