# saints-equities

The data pipeline behind the **Equities** section of Saint's Terminal (phase 1: Pulse,
Regime & factors, world Heatmaps, Health).

Python jobs run on GitHub Actions, fetch free public market data, and publish JSON files
to the **`equities-data`** branch. The app reads them from:

```
https://raw.githubusercontent.com/StRicch/saints-equities/equities-data/data/equities/<file>
```

`main` holds only code. `equities-data` is replaced by a single fresh commit on every run,
so it never grows; history is kept inside the files (`data/equities/history/<name>-YYYY-MM.jsonl`,
kept forever).

**No API keys are needed for phase 1.**

## Files

| File | What | Refreshed |
|---|---|---|
| `pulse.json` | Indices, VIX, DXY, oil, gold, US 2y/10y, 11 sector ETFs, S&P 500 breadth, Fed odds, "what matters" | every run |
| `regime.json` | Factor ETFs vs SPY, momentum-crash warning, VIX term structure, HY spread, curve, risk label | every run |
| `heatmaps.json` | One treemap per market: US, UK, EU, DE, FR, JP, HK, AU | every run |
| `health.json` | Last run, each job, each source | every run |
| `cache/constituents.json` | Index member lists (internal) | monthly |
| `cache/weights.json` | Tile weights: 20-day average traded value in USD (internal) | daily |

Every file has the same envelope: `schema`, `last_updated` (UTC), `source`, `stale_after_min`
(90), `errors`, `data`. The full contract lives in the Saint's Terminal repo
(`docs/equities-data-contract.md`).

## Sources and their terms

| Source | Used for | Status |
|---|---|---|
| Yahoo Finance `v8/finance/spark` and `v8/finance/chart` | All prices; volume for tile weights | **Unofficial.** No published terms for these endpoints; they can throttle or change without notice. Only the keyless public endpoints are used: no sign-in, no cookie/crumb, no yfinance. Market caps need the signed-in API, so tile size is traded value instead. |
| FRED (St. Louis Fed) `fredgraph.csv` | DGS3MO, DGS2, DGS10, BAMLH0A0HYM2 | Official and public. The ICE BofA high-yield series is licensed by ICE and FRED only serves about 3 years of it, so `pctile_5y` covers what FRED provides. |
| Polymarket gamma API and CLOB prices-history | Next FOMC decision odds and change vs a week ago | Public, keyless. |
| Wikipedia API (`action=parse`) | Constituent lists | Public, CC BY-SA. Parsed monthly; the cached list is used if a page fails to parse. |

## Rules

* **What matters** (`pulse.py`, `what_matters`): at most five sentences from fixed rules
  (S&P move and breadth, sector leader/laggard, VIX level or jump, 5 bp+ yield moves,
  Fed odds, breadth extremes, 2%+ oil or dollar moves).
* **Regime** (`regime.py`, `score`): three rules, each +1/0/−1: VIX/VIX3M below 0.95 or
  above 1.0; HY spread 0.10 pt tighter or 0.25 pt wider over a month; S&P 500 above or below
  both its 50 and 200-day averages. Score ≥ 2 is risk-on, ≤ −2 risk-off, else choppy.
* **Momentum crash**: MTUM minus SPY over one week at −3 percentage points or worse.
* **Sectors**: GICS where the list gives it; other schemes (ICB, Prime Standard, Hang Seng
  sub-indices, Nikkei sectors) are mapped by keyword rules in `sectors.py`; unmatched is `Other`.
* **Japan**: the Nikkei 225 is price-weighted, so its top 100 by weight are the 100
  highest-priced members.
* **UK** prices are in pence (`currency: "GBp"`), as the LSE quotes them.

## Schedule (UTC)

* Every 30 minutes, 13:00–21:30 on weekdays. The `:30` runs are skipped outside
  14:30–21:00 UK time, which allows for British Summer Time.
* Hourly otherwise, weekends included.
* Daily at 05:30: the heavy weights job.
* Constituents: the first run of each month, or whenever the cached list is missing.

Runs never overlap (`concurrency: equities`). One failing source or job never stops the
others: a failed job keeps its previous file (with its old `last_updated`, so the app shows
it as stale) and records the error in that file's `errors` and in `health.json`.

## Run it by hand

* **On GitHub:** Actions → *equities* → *Run workflow* (leave "Run every job now" ticked
  to also refresh constituents and weights).
* **Locally** (Python 3.12):

```
pip install -r requirements.txt
python -m pytest -q equities/tests          # no network needed
python -m equities.run --data-dir out/data/equities --force-all
python -m equities.run --data-dir out/data/equities --only pulse,regime
```

## Layout

```
equities/common.py        HTTP with retries, envelope writer, history append, health recorder
equities/series.py        daily close series and changes
equities/markets.py       heatmap markets and ticker mapping
equities/sectors.py       sector names -> GICS
equities/sources/         yahoo.py fred.py polymarket.py wikipedia.py
equities/jobs/            constituents.py weights.py heatmaps.py pulse.py regime.py
equities/run.py           decides what is due and runs each job in isolation
equities/tests/           tests against saved sample responses (no network)
scripts/                  fetch_data.sh (previous data in), publish.sh (orphan commit out)
```
