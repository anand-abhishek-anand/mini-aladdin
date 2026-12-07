# Learning note 04: Valuation and performance analytics (Milestone 4)

Milestone 3 answered "what do I own and what did it cost?". This milestone answers "how well did
it do, and how much risk did it take?". Two rules run through all of it:

1. **Separate the investments from the investor.** Deposits and withdrawals change how much money
   is in the portfolio, not how well it was managed.
2. **No number without enough data.** A statistic that needs more history than exists is shown as
   "—" with the reason, never estimated.

Read with the code open: `engines/portfolio/valuation.py` (daily values),
`engines/analytics/performance.py` (statistics), `services/analytics_service.py` (wiring).

---

## 1. From a ledger to a daily value series

The ledger gives holdings at any date; the stored closes give prices. `value_daily()` walks the
trading calendar (NIFTY 50's trading days, so exchange holidays are skipped) and on each day:

1. applies that day's transactions (a weekend deposit lands on Monday);
2. marks each open position at the latest close, **at most 5 trading days old** (a holiday or a
   provider gap). Older than that, or no price yet: the day's value is **unknown**, not guessed;
3. records cash, market value, total value `V_t`, and the day's external flow `F_t`
   (deposits minus withdrawals).

Two pricing decisions matter:

* **Traded close, not adjusted close.** The ledger already books dividends as cash. Valuing at a
  dividend-adjusted close would count each dividend twice.
* **Split-consistent units.** Yahoo divides all prices *before* a split by the split ratio. Your
  ledger holds the shares you really had. So on dates before a recorded 1:2 split, 10 shares are
  valued as 20 × the adjusted close (which equals 10 × the real close). The test
  `test_split_adjusted_history_is_marked_in_post_split_units` shows the value is unchanged across
  the split.

**Try it:** `POST /api/v1/portfolios/{id}/analytics/snapshots`, then look at the
`portfolio_snapshots` table in psql. Each row is one day.

---

## 2. Time-weighted vs money-weighted return

A worked example (in lakhs):

| | Start | Deposit | Market move | End |
|---|---|---|---|---|
| Year 1 | 1.0 | | +50% | 1.5 |
| Year 2 | 1.5 | **+10.0** at the start | −20% | 9.2 |

* **TWR** links the two years and ignores the deposit: 1.5 × 0.8 − 1 = **+20%**. This grades the
  *investments*: what ₹1 left alone would have done.
* **MWRR** (the IRR) solves `−1 − 10/(1+r) + 9.2/(1+r)² = 0`, giving **r = −15.2% a year**. The
  investor put in 11 lakh and ended with 9.2: they added most of their money just before the fall.

Both are correct. They answer different questions: "was the stock picking good?" (TWR) and "how
did *my money* do?" (MWRR). A fund manager does not control your deposit timing, so funds report
TWR (the GIPS standard requires it).

### The daily TWR formula and its one subtle choice

For each day, `r_t = (V_t − F_t) / V_{t−1} − 1`, and the TWR is `∏(1 + r_t) − 1`.

This treats a flow as arriving **at the close**. That matches how this app is used: you deposit,
buy at roughly the closing price, and the valuation happens at the close. With ₹1,100 of a stock
that falls 10%, plus ₹1,000 deposited and invested at the close:
`(1,990 − 1,000) / 1,100 − 1 = −10%`, exactly the stock's move, whatever the deposit size
(`test_twr_ignores_deposits_and_withdrawals`).

Two days need the other convention (the flow arrives at the **start** of the day,
`r_t = V_t / (V_{t−1} + F_t) − 1`):

* the **first day**: `V_{t−1} = 0`, so the end-of-day formula divides by zero;
* a deposit **larger than the existing portfolio**: with ₹1,000 invested, depositing ₹5 lakh and
  buying 2% below the close is ₹10,000 of gain. Divided by ₹1,000, that is a "+1,000% day" that
  would wreck every statistic.

Every TWR implementation makes such a choice. What matters is choosing deliberately and
documenting it. It is printed under *Method and assumptions* on the page.

### MWRR: solving NPV = 0

`xirr()` finds `r` with `Σ cf / (1 + r)^(days/365) = 0` (Excel's XIRR convention: money in is
negative, money out and the final value positive). It uses **bisection**: start with an interval
where the NPV changes sign, halve it 500 times. That is slower than Newton's method, but bisection
cannot diverge, and with a few dozen cash flows the time is irrelevant. For spans under a year it
reports the un-annualised period return. "−3% in two months" is honest; "−17% a year" is an
extrapolation.

---

## 3. Annualisation and why CAGR waits a year

India trades about **252 days a year**. With daily returns:

* mean return × 252 = annual mean (arithmetic);
* standard deviation × √252 = annual volatility (the "square-root-of-time" rule, which assumes
  days are independent; in reality they are not quite);
* CAGR = `(growth)^(365.25 / calendar days) − 1`, using calendar time.

CAGR is **refused for windows under a year**. Three good weeks at +8% would annualise to about
+280%. The number is mathematically correct and completely misleading. GIPS forbids annualising
periods under a year for the same reason.

The risk-free rate (default 6.5%, the 91-day T-bill as proxy) is converted to a daily rate
**geometrically**: `(1.065)^(1/252) − 1 = 0.02499%` a day. Compounded over 252 days, that gives back
exactly 6.5%. Dividing by 252 would not.

---

## 4. Risk-adjusted returns

Daily mean 0.05%, daily standard deviation 1%, risk-free 6.5%:

* annual volatility = 1% × √252 = **15.87%**;
* **Sharpe** = (0.05% − 0.02499%) / 1% × √252 = **0.40**: excess return per unit of total risk;
* **Sortino** replaces the standard deviation with **downside deviation**: the root-mean-square of
  only the shortfalls below the target, averaged over *all* days. Upside volatility is not risk to
  an investor;
* **Calmar** = CAGR / |maximum drawdown|: return per unit of worst pain.

**How precise is a Sharpe ratio?** Its standard error is roughly √((1 + SR²/2) / years). Over 3
years, a Sharpe of 0.4 is **0.4 ± 0.6**: you cannot tell it from zero, or from 1.0. This is why
the app shows how many observations each number rests on, and why the minimum is a setting.

### Drawdowns

The wealth path 100 → 120 → 90 → 108 → 130 → 117 has two drawdowns:

* 120 → 90 = **−25%** (the maximum), recovered when 130 beat 120;
* 130 → 117 = −10%, not yet recovered.

The average drawdown is (−25% − 10%) / 2 = −17.5%. The starting value counts as a high, so a loss on
day one is a drawdown. Drawdown is measured on the TWR wealth index, so a big withdrawal is not
mistaken for a crash.

---

## 5. Against a benchmark

Align first: keep only days on which **both** have a return. A missing day is **never** filled
with 0%. That would invent a flat day and bias beta towards zero (`align()`).

| Metric | Formula (daily, then annualised) | Question |
|---|---|---|
| Beta | cov(rp, rb) / var(rb) | How much does it move when the market moves 1%? |
| Alpha (active return) | mean(rp − rb) × 252 | Did it beat the index, ignoring risk? |
| Jensen's alpha | [(mean rp − rf) − β (mean rb − rf)] × 252 | Did it beat what CAPM predicts *for the beta taken*? |
| Tracking error | std(rp − rb) × √252 | How differently from the index does it behave? |
| Information ratio | active return / tracking error | Was the difference worth it? |
| Treynor | (mean rp − rf) × 252 / β | Excess return per unit of *market* risk |

The tests use a portfolio built as exactly `rp = 0.0005 + 1.5 · rb`. Beta must come out as 1.5,
and Jensen's alpha as `(0.0005 + 0.5 · rf_daily) × 252`, both to within 1e-9.

Two honesty notes:

* **NIFTY 50 is a price index.** It excludes dividends, so a portfolio that collects dividends has
  a small built-in edge (about 1–1.5% a year). The fair comparison is the NIFTY 50 *Total Return*
  index, which Yahoo does not provide.
* **Day one is excluded from the benchmark.** On the first day your money entered the market at
  the close. The index's move from the previous close happened before you were invested.

---

## 6. Contribution: what drove the return?

Each day, every holding's profit is `ΔMarket value + trade and dividend cash`, and these sum
*exactly* to the day's gain `V_t − V_{t−1} − F_t`. A holding's contribution is the sum over days
of (its profit ÷ that day's capital).

From the end-to-end test of this milestone (real Yahoo prices, Jan 2023 to Dec 2026):

| Holding | Rupees | Contribution |
|---|---|---|
| ITC | **−₹5,637** | **+0.54%** |
| INFY | −₹35,460 | −6.21% |
| TCS | −₹59,215 | −7.07% |

ITC lost money but contributed positively. That is not a bug (an independent pandas
recomputation gives the same +0.541%). ITC's gains came in 2023–24, when the portfolio was
smaller, and its losses in 2025–26, when each rupee was a smaller share of the capital.
Contribution weighs each day by that day's capital, rupees do not. The contributions also sum to
−12.75%, not the −15.73% TWR: daily contributions add, but returns compound, and the 2.98%
difference belongs to no single holding.

(Brinson attribution, which splits active return into *allocation* and *selection*, needs the
benchmark's constituent weights. That is deferred.)

---

## 7. Correlation and covariance

The matrix uses **adjusted** closes (a holder of the stock earned the dividend) and only dates on
which **every** listed holding traded. In the test portfolio TCS and INFY correlate at 0.78 (same
sector, same clients); ITC at 0.13–0.18 with both. That is diversification you can see.

The caveat: correlations estimated from one year are noisy, and they **rise in crashes**, exactly
when you need diversification. Milestone 5's stress tests address this.

---

## 8. Snapshots: a projection, again

`portfolio_snapshots` stores the daily series, rebuilt whole like `holdings` in Milestone 3:

* on demand: `POST /api/v1/portfolios/{id}/analytics/snapshots`;
* nightly: the price-sync task queues `portfolio.snapshot_all` when it finishes.

Analytics do **not** read snapshots. They recompute from the ledger and prices on every request
(a few hundred milliseconds for four years), so a stale snapshot can never skew a metric.
Snapshots serve as the stored record for reports (Milestone 10).

**Try it:** run the job by hand and count rows:

```powershell
docker compose exec worker python -c "from app.core.database import get_session_factory; from app.tasks.portfolio_tasks import run_snapshot_all; print(run_snapshot_all(get_session_factory()()))"
```

---

## Self-check questions

1. You invest ₹1 lakh, it doubles, then you add ₹9 lakh and the portfolio falls 10%. Compute the
   TWR. Is the MWRR higher or lower, and why? (TWR: 2 × 0.9 − 1 = +80%; MWRR is lower: most of
   the money only saw the fall.)
2. Why must a missing benchmark day be dropped rather than treated as a 0% return?
3. A 2-month window shows a CAGR of +95%. What is wrong with showing it?
4. Why is the risk-free rate converted with `(1 + rf)^(1/252) − 1` and not `rf / 252`?
5. Valuing at the adjusted close would make dividends count twice. Explain how.
6. A Sharpe of 0.8 from 18 months of data: roughly what is its standard error, and what would
   you conclude?
