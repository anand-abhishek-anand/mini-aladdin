# Learning note 02: Market data (Milestone 2)

Every number Mini-Aladdin will ever show (portfolio value, returns, risk, ML features) starts as
a daily price. If prices are wrong, everything downstream is wrong *with confidence*. This
milestone is therefore less about fetching data and more about **trusting** it: knowing where
it came from, how old it is, and what is wrong with it.

Read with the code open. Each section ends with **Try it**.

---

## 1. The vocabulary: OHLCV, close, adjusted close

One **bar** = one instrument on one trading day:

| Field | Meaning |
|---|---|
| Open | first traded price after the 09:15 IST open |
| High / Low | highest / lowest traded price of the day |
| Close | official closing price (NSE: weighted average of the last 30 minutes, not the last trade) |
| Volume | number of shares traded (indices have none: you cannot trade an index itself) |
| Adj. close | close **rewritten backwards** to remove the effect of splits and dividends |

**Why adjusted close exists.** Suppose a stock closes at ₹1,000, then does a 1:2 split (each
share becomes two). Next day it trades at ₹500. Nothing bad happened (you hold twice as many
shares) but the raw close shows a −50% "crash". Adjusted close divides every *earlier* price by
2, so the series is continuous and returns are correct.

Dividends work the same way, just smaller. If a company pays ₹10 and the stock goes ex-dividend
at ₹500, the price drops by about ₹10. Adjusted close scales earlier prices by
`1 − 10/500 = 0.98` so the drop is not counted as a loss.

Rules this project follows:

* **Returns, risk, ML** → adjusted close (total-return view).
* **"What did it trade at that day?"**, the ledger, cost basis → raw close. Your contract note
  says ₹1,000, not ₹490.
* Adjusted values *change* every time a new dividend happens, which is why re-syncs **update**
  old rows (see §5) and why ML features must be built carefully (Milestone 6).

**Try it:** on the Market data page pick a stock with recent dividends (e.g. `ITC.NS`, 1Y range)
and toggle **Close / Adjusted**. The two lines diverge further the further back you go.

---

## 2. The adapter pattern: `app/providers/`

```
MarketDataService ──uses──▶ MarketDataProvider (abstract)
                               ├── YFinanceProvider  (real, unofficial Yahoo data)
                               ├── DemoProvider      (synthetic, labelled)
                               └── FakeProvider      (tests only, scripted)
```

`MarketDataProvider.fetch_daily_bars(symbol, start, end)` must return a pandas DataFrame with
exactly `BAR_COLUMNS`, or raise one of a **small set of typed errors**: `SymbolNotFoundError`,
`NoDataError`, `RateLimitedError`, `ProviderUnavailableError`.

**Why:** the rest of the system never imports `yfinance`. When you later move to a licensed
vendor (NSE data products, a broker API) you write one new class; the service, validation,
database and UI do not change. And tests use `FakeProvider`, so they never touch the internet
and are fast and deterministic.

**Why typed errors:** "Yahoo is rate limiting us" (retry later, keep old data) and "this symbol
does not exist" (tell the user, don't retry) need different handling. A bare `Exception` cannot
express that. Each error carries `code` and `retryable`, and the service maps them to HTTP
422 / 502.

**yfinance caveats** (read before trusting it):

* It scrapes Yahoo's website API; it is **unofficial**, unlicensed for redistribution, and can
  break when Yahoo changes things. That is why the UI says so on every screen.
* `end` is **exclusive** (asking for `end=2026-12-08` returns up to the 7th). The adapter adds a day.
* By default yfinance hides exceptions and returns an empty frame. We set
  `yf.config.debug.hide_exceptions = False` so failures become typed errors instead of
  "no data".
* We ask for `auto_adjust=False, actions=True` to get *both* close and adj close plus split and
  dividend columns. With `auto_adjust=True` the raw close is silently replaced.
* Transient failures are retried with **exponential back-off**: wait 2 s, then 4 s. Doubling
  the wait avoids hammering a server that is already struggling.

**Try it:** `python -m app.cli sync NOTREAL.NS` prints a 422 `SYMBOL_NOT_FOUND`, and no rows are
written.

---

## 3. Synthetic data, honestly: the demo provider

The demo provider exists so the app works offline and in CI. It is **never** a silent fallback:
it is stored as `source="demo"`, flagged `is_synthetic`, and the UI shows an amber
*Synthetic demo data* banner.

It uses **Geometric Brownian Motion**, the textbook stock-price model:

```
S(t+1) = S(t) · exp( (μ − σ²/2)·Δt + σ·√Δt·Z ),      Z ~ N(0, 1),   Δt = 1/252
```

Step by step:

1. `Z` is a standard normal random number: the day's "surprise".
2. `σ·√Δt` scales an *annual* volatility to *one day*. Volatility grows with √time, so with
   σ = 25% a day is 25%/√252 ≈ 1.6%.
3. `μ·Δt` is the day's share of the expected annual return.
4. `−σ²/2·Δt` is the **Itô correction**. Without it, the *median* path would grow at μ but the
   mean would grow faster (exp of a normal is skewed). It makes the expected price grow at
   exactly μ.
5. `exp(...)` keeps prices positive and makes **log-returns normal**, so returns compound.

Engineering details worth copying:

* **Deterministic:** the seed is `sha256(symbol)`, not Python's `hash()`, which is randomised
  per process. Same symbol → same prices on every machine.
* **Range-independent:** all random numbers are drawn from a fixed epoch (2010-01-04) in one
  `(n, 5)` block, so asking for 2024 alone or 2010–2026 gives identical 2024 prices.
* Prices are rounded to the NSE **tick size** (₹0.05).

What GBM gets wrong (and why it's only demo data): real returns have **fat tails** (crashes
happen far more often than a normal distribution says), **volatility clustering** (calm and
turbulent periods), jumps on news, and no dividends or splits. Milestone 5 (risk) shows why
this matters: a normal model underestimates VaR.

---

## 4. Validation: `app/engines/market_data/validation.py`

`validate_bars` is a **pure function**: data in, report out, no database. Each problem gets a
**severity** that decides what happens:

| Severity | Effect | Examples |
|---|---|---|
| ERROR | row **rejected**, never stored | `MISSING_VALUES`, `NON_POSITIVE_PRICE`, `HIGH_BELOW_LOW`, `NEGATIVE_VOLUME`, `FUTURE_DATE` |
| WARNING | stored, flagged for a human | `ABNORMAL_MOVE` (>20% equity / >10% index), `ZERO_VOLUME`, `STALE_PRICE_RUN`, `OHLC_INCONSISTENT`, `MISSING_DATES` |
| INFO | stored, anomaly explained | `MOVE_EXPLAINED_BY_SPLIT`, `MOVE_EXPLAINED_BY_ADJUSTMENT` |

Why not reject everything suspicious? A 25% move can be real (results day, a merger, the
March 2020 crash). Deleting real data is as bad as keeping bad data. Rejection is reserved for
values that are **impossible**, not merely unusual.

Why the thresholds differ: NSE puts individual stocks in 2–20% price bands, and index-wide
circuit breakers trigger at 10/15/20%. So a 12% index move is extraordinary, but a 12% stock
move is an ordinary bad day.

**A real case from building this milestone.** The first real sync of `RELIANCE.NS` returned a
bar for 2026-12-07 with **Close = NaN**: Yahoo had published the day before its data was
complete. Validation rejected it (`MISSING_VALUES`), the rest of the history was stored, and the
freshness badge correctly says *Delayed*. The next sync re-fetches the last 7 days (the
**overlap window**) and picks up the corrected bar. Without validation, a NaN close would have
reached the portfolio valuation in M4 as `NaN` total value.

**Missing dates** need a calendar. NSE closes on ~15 weekday holidays a year (Diwali, Holi,
Republic Day…). We do not hard-code a holiday list (it changes yearly and we'd have to maintain
it). Instead, the dates on which **NIFTY 50** has a bar *are* the trading calendar. If the index
traded and the stock didn't, that's a real gap. If NIFTY isn't synced yet we fall back to
weekdays and say so (`calendar_source`), because holidays then appear as false gaps.

**Try it:** add a unit test to `tests/unit/test_market_engines.py` with a bar where
`high < low` and check it lands in `rejected_dates`.

---

## 5. Storing it: idempotent upsert

A sync must be safe to run twice. Re-running it should **not** create duplicates, and it should
**fix** rows the provider corrected (new adjusted closes after a dividend).
`upsert_prices` uses PostgreSQL's:

```sql
INSERT INTO prices (...) VALUES (...)
ON CONFLICT (instrument_id, source, trade_date) DO UPDATE SET close = EXCLUDED.close, ...
WHERE (prices.close, prices.adj_close, ...) IS DISTINCT FROM (EXCLUDED.close, EXCLUDED.adj_close, ...)
RETURNING (xmax = 0) AS inserted
```

* The unique constraint `(instrument_id, source, trade_date)` makes duplicates impossible at the
  database level. Code can have bugs; constraints can't be bypassed.
* `WHERE ... IS DISTINCT FROM` skips rows that didn't change, so a re-sync touches nothing.
  (`IS DISTINCT FROM` treats NULL = NULL as equal, unlike `<>`.)
* `xmax = 0` is a PostgreSQL trick: a freshly inserted row has no deleting transaction, so its
  hidden `xmax` column is 0, while an updated row has one. It lets one statement report
  *inserted vs updated*.
* Prices are `NUMERIC(18,4)` and built as `Decimal(str(round(x, 4)))`, never `Decimal(float)`,
  which would capture float noise like `1341.5999999999999`.

Every sync also writes a **`data_sync_runs`** row (who, when, which provider, how many rows
inserted/updated/rejected, which issues) and an audit-log entry. The *Recent sync runs* table
on the page reads from it. When numbers look odd, this is where you look first.

**Try it:** sync `RELIANCE.NS` twice from the UI. The second run reports `0 new, 0 updated`.

---

## 6. Freshness: `app/engines/market_data/freshness.py`

"Is this data current?" sounds simple. The rules:

* NSE closes 15:30 IST, and free EOD data is reliably available by about **18:00 IST**. Before
  that, the latest *expected* bar is the previous trading day.
* `lag` = trading days between the latest stored bar and the expected one.
* **FRESH** (lag 0) · **DELAYED** (1–3 weekdays: a holiday or a late provider) · **STALE**
  (more, sync is failing) · **NO_DATA**.

All times are computed in `Asia/Kolkata`, never the server's local zone: a server in UTC would
think "today" starts at 05:30 IST. The badge shows icon + words, never colour alone, so it works
for colour-blind users.

---

## 7. Speed: caching with version keys (`app/core/cache.py`)

Price history for 5 years is ~1,250 rows. Reading it is fast, but the page asks often, so it is
cached in Redis for 10 minutes. The hard part of caching is **invalidation**: after a sync the
cached copy is wrong.

Instead of finding and deleting every cached key for a symbol (all the date ranges, all the
sources), each key embeds a **version number**:

```
prices:v{N}:RELIANCE.NS:yfinance:2025-12-08:2026-12-08
```

A sync does `INCR prices:version`. Every old key is now unreachable and expires on its own TTL.
One atomic operation and no key scanning.

**Graceful degradation:** if Redis is down, `RedisCache` logs once, backs off for 30 s and the
app reads from PostgreSQL directly. A cache must never be the reason a page fails. Without
`REDIS_URL`, a `NullCache` is used.

---

## 8. Background work: Celery + Redis

Syncing 59 instruments from Yahoo takes minutes. An HTTP request shouldn't wait that long:
browsers and proxies time out. So `POST /market-data/sync-all`:

1. validates the provider name,
2. puts a **message** on a Redis list (the *broker*) and returns `202 Accepted` + a `task_id`
   immediately,
3. a separate **worker** process (`celery ... worker`) takes the message and runs the sync,
   pausing 1 s between instruments to be polite to Yahoo,
4. `GET /market-data/jobs/{task_id}` reports `PENDING / STARTED / SUCCESS / FAILURE`.

**Beat** is Celery's scheduler: it enqueues `market.sync_all` Monday–Friday at 18:30 IST,
after EOD data is available. Runs it starts are recorded as `SCHEDULED`; button presses as
`MANUAL`. A failure on one instrument is logged and the rest continue.

Windows note: Celery's default process pool doesn't work on Windows. Run the worker in Docker
(`docker compose up -d worker`) or on the host with `--pool=solo`.

---

## 9. The chart

* **Line** for price over time (continuous change), and **volume as a separate chart** below,
  never a second y-axis. Two scales on one chart let the designer make any correlation appear by
  stretching one axis.
* Both charts share a crosshair (`syncId`), so hovering one shows the same day in both.
* One series colour, a light grid, and a table of the latest 10 bars for anyone who can't use the
  chart (screen readers, exact values).
* The charting library is **lazy-loaded**: the System status page doesn't download it.

---

## Self-check questions

1. Why must portfolio cost basis use raw close, but a 5-year return use adjusted close?
2. A sync returns 1,000 rows and rejects 3. Is that a failed sync? What does the user see?
3. Why is a NIFTY bar the right definition of "a trading day"? When would it be wrong?
4. Why `INCR` a version instead of deleting keys after a sync?
5. What would go wrong if the demo provider silently replaced Yahoo when Yahoo was down?
