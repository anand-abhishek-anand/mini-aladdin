# Learning note 05: The risk engine (Milestone 5)

Milestone 4 looked backwards: "how did the portfolio do?". This milestone looks one step ahead:
"how much could it lose, and where would the loss come from?". Two rules run through all of it:

1. **VaR is a threshold, never the maximum loss.** Every VaR the app shows carries a sentence
   saying so, next to the CVaR that describes the tail beyond it.
2. **Refuse, don't drop.** If one holding lacks enough price history, VaR is refused and the
   holding is named. Silently leaving it out would make the portfolio look safer than it is.

Read with the code open: `engines/risk/var.py` (three VaR models), `engines/risk/decomposition.py`
(where the risk comes from), `engines/risk/stress.py` (scenarios), `services/risk_service.py`
(wiring and storage).

Every number below comes from the end-to-end run of this milestone: the "Long-term India"
portfolio (TCS, INFY, ITC plus cash, ₹4,99,688.61 on 4 Dec 2026), 246 daily returns from real
Yahoo prices, 5 Dec 2025 to 4 Dec 2026.

---

## 1. What a VaR number says

> Historical: with 95% confidence, the loss over 1 trading day should not exceed **₹9,770**
> (1.96%). On the worst 5% of outcomes it is larger, averaging **₹13,663** (CVaR, also called Expected Shortfall).

Read it as: "on 19 days out of 20, the day's loss stays below ₹9,770; on the 20th it is worse,
₹13,663 on average." Three things are fixed in that sentence and must always be stated:

| Ingredient | Here | Change it and VaR changes |
|---|---|---|
| Confidence | 95% | 99% → ₹18,045 |
| Horizon | 1 trading day | 10 days → ₹26,951 |
| Data window | 5 Dec 2025 – 4 Dec 2026 | a window with a crash gives a much higher VaR |

**VaR is not the maximum loss.** The worst day in this very window lost 4.28% (₹21,388), 2.2× the
95% VaR. The maximum possible loss of a long equity portfolio is everything invested.

---

## 2. Three models, three sets of assumptions

All three use today's holdings and weights, held fixed over the horizon. Weights are fractions of
the *total* value, so cash (riskless here) dilutes the risk.

### Historical simulation

Take the last N days of each holding's actual return, apply today's weights, and you have N
"what if that day happened again?" portfolio returns. Sort the losses: with N = 246 and 95%,
the tail holds `ceil(246 × 0.05) = 13` outcomes. **VaR is the 13th-worst loss, CVaR the mean of
the 13 worst.** Because CVaR averages losses that are all ≥ VaR, CVaR ≥ VaR by construction.

* No distribution is assumed: fat tails and skew in the data are kept.
* It cannot imagine anything worse than the window contains, and it weighs last year's calm day
  the same as yesterday's turmoil.

### Parametric (variance-covariance, normal)

Assume portfolio returns are normal with standard deviation `σ_p = √(wᵀΣw)` from the sample
covariance Σ. Then:

* `VaR = z_c · σ_p · √h` (with `z` = 1.2816, 1.6449, 2.3263 at 90/95/99%);
* `CVaR = σ_p · √h · φ(z_c) / (1 − c)` (φ is the normal density). At 95%: 2.063 σ.

The mean is set to zero by default. Over a day or two it is tiny next to σ, and a year's sample
mean is mostly noise: a lucky year would *lower* the VaR. The inverse normal comes from Python's
standard library (`statistics.NormalDist`), so no scipy is needed.

### Monte Carlo

Draw 10,000 days (or h-day paths) of correlated asset returns from a multivariate normal with the
same Σ, compound each path, apply the weights, and read off the quantile as in the historical
method. **The seed is stored with the run**, so the same seed and data reproduce the result
exactly. The Student-t option fattens the tails but rescales them to the *same* covariance. Only
the shape changes, not the volatility. A covariance with tiny negative eigenvalues (from rounding)
is repaired by clipping them to zero, and the run says so.

### Putting them side by side

| 1-day, ₹ | 90% VaR | 95% VaR | 99% VaR | 99% CVaR |
|---|---|---|---|---|
| Historical | 6,741 | 9,770 | **18,045** | 19,784 |
| Parametric | 7,636 | 9,801 | **13,861** | 15,880 |
| Monte Carlo (normal) | 7,627 | 9,651 | 13,955 | 16,148 |

At 95% the models agree within 2%. At 99% the historical VaR is **30% higher** than the normal
models. The real returns have fatter tails than a normal distribution allows, and the normal
models understate the extreme. The spread between models is itself information: **model risk**.

Monte Carlo also reports its own uncertainty: with 10,000 paths the 95% VaR is good to about
±₹296. (This comes from the binomial spread of how many paths land in the tail. More paths
narrow it as 1/√n.)

Independent check: recomputing the historical and parametric figures from the database prices
with plain Python (no numpy) gives exactly ₹9,769.96, ₹18,045.06 and ₹9,800.70.

---

## 3. Horizon: the square-root-of-time rule and its limits

If days are independent, variance adds up, so σ grows with √h: a 10-day parametric VaR is
√10 = 3.16 times the 1-day one (₹9,801 → ₹30,993).

The historical method instead compounds each holding's actual returns over every overlapping
10-day window. 246 daily returns give 237 windows, but **neighbouring windows share 9 of their 10
days**: only about 24 of them are independent. The run lists this as a limitation, and at 99% the
tail holds just 3 windows, so the app flags a "thin tail".

---

## 4. Where the risk comes from: Euler decomposition

Portfolio volatility `σ_p = √(wᵀΣw)` is *homogeneous of degree one* in the weights: double every
weight and σ_p doubles. Euler's theorem then splits it exactly:

`σ_p = Σᵢ wᵢ · ∂σ_p/∂wᵢ = Σᵢ wᵢ · (Σw)ᵢ / σ_p`

Each term is a holding's **component contribution**. Divided by σ_p, the terms are risk shares
that add up to 100% (the tests check this to 1e-12).

| Holding | Weight (of total) | Risk share | Beta | Component VaR (95%, 1d) |
|---|---|---|---|---|
| TCS | 35.7% | **55.6%** | 0.76 | ₹5,445 |
| INFY | 23.4% | 35.7% | 0.74 | ₹3,501 |
| ITC | 18.1% | **8.7%** | 0.74 | ₹855 |
| *Total* | 77.2% (+22.8% cash) | 100% | | ₹9,801 = parametric VaR |

TCS carries over half the risk with a third of the money: it is volatile *and* highly correlated
with INFY (same sector, same clients). ITC does the opposite: low correlation with the IT pair
means it *offsets* some of their moves.

Two portfolio-level summaries:

* **Diversification ratio** = Σwᵢσᵢ / σ_p = **1.22**. With every pair perfectly correlated it
  would be 1.00, and VaR would be ₹11,922 instead of ₹9,801. Diversification is saving ₹2,121 of
  1-day VaR.
* **Average pairwise correlation** = 0.36.

### Concentration

On the *invested* part (cash excluded, or holding cash would make one stock look diversified):

* **HHI** = Σ(share²) = 0.360; **effective number of holdings** = 1/HHI = **2.8**. The portfolio
  behaves like 2.8 equal positions.
* Flags (illustrative thresholds, not regulations): TCS is 46.2% of the invested value;
  Information Technology is 76.5%.

---

## 5. Stress tests: "what if?" with no probability

A stress test applies an instant move and revalues each holding: `P&L = value × shock`. This is
exact for plain shares, with no options or leverage. Each holding's shock comes from the most
specific rule: **symbol, then sector, then market × beta** (beta to NIFTY 50; beta = 1 is assumed
and flagged when the history is too short).

| Scenario | P&L | Of total value |
|---|---|---|
| Market −10% (beta-scaled) | −₹28,830 | −5.77% |
| Market −20% | −₹57,659 | −11.54% |
| IT sector −15% | −₹44,303 | −8.87% |
| Financials −15% | ₹0 | 0.00% (no financials held) |
| TCS −25% (largest holding) | −₹44,555 | −8.92% |
| Rates +100 bp (illustrative) | +₹2,047 | +0.41% |
| Worst day in the window (3 Jun 2026) | −₹21,388 | −4.28% |

Points worth noticing:

* A **market fall hurts less than 10%** (5.77%): the holdings' betas are about 0.75, and 23% is
  cash.
* A **single-stock or sector shock hurts more than the market fall**. That is concentration,
  made visible.
* "Financials −15%" costing nothing is a correct answer. It shows what the portfolio is *not*
  exposed to.
* The **rate scenarios** use a deliberately labelled, illustrative sector sensitivity table
  (banks −3%, real estate −6%, IT +1% per +100 bp...). It shows how such a scenario is built;
  the figures are not estimates.
* The **historical replay** re-runs the actual worst day (or h-day stretch) for today's
  holdings, using each holding's real return over those days.

Two **risk-model stresses** change the model instead of the prices:

* *Volatility doubles*: parametric VaR doubles (₹9,801 → ₹19,601), by construction;
* *Correlations go to 1*: VaR rises to ₹11,922 (+21.6%). In a crash correlations rise, so the
  diversification benefit shrinks exactly when you need it.

Custom scenarios combine a market move (optionally beta-scaled) with sector and stock shocks
(−100% to +500%). Shocks on stocks or sectors you do not hold are reported as having no effect.

---

## 6. Every run is a record

Each VaR run writes four rows to `risk_analysis_results` (one per method, one for the full report
with the decomposition), sharing a `run_group`. Each stress run writes one row. Every row stores
the model, confidence, horizon, data window, parameters (including the Monte Carlo seed), the full
result, assumptions and limitations, plus an audit-log entry. Download any run as CSV or JSON
from the page, or:

```powershell
curl.exe -H "Authorization: Bearer <token>" "http://localhost:3000/api/v1/portfolios/<id>/risk/runs/<run-id>/export?format=csv" -o run.csv
```

**Try it:** run the same settings twice with seed 42. The Monte Carlo numbers are identical. Run
again with no seed: they move by roughly the stated sampling band.

---

## 7. What is not here yet

* **VaR backtesting** (Kupiec's test: does a 95% VaR get breached on about 5% of days?). It
  needs a history of VaR forecasts; it belongs with the ML milestone's walk-forward setup.
* **Time-varying volatility** (EWMA/GARCH). Today's model weights the whole year equally;
  Milestone 6 forecasts volatility.
* **Cornish-Fisher VaR** (a normal VaR corrected for skew and kurtosis).

---

## Self-check questions

1. A 95% 1-day VaR is ₹10,000. Over 200 trading days, about how many days would you expect a
   loss above ₹10,000 if the model is right? (About 10.) What would 25 such days tell you?
2. Why is CVaR always at least as large as VaR, whichever model is used?
3. The historical 99% VaR here is 30% above the parametric one, but at 95% they agree. Explain
   both facts with one property of real returns.
4. A holding has 10% of the weight and 25% of the risk share. Give two different reasons this
   could happen.
5. Why measure concentration on the invested part rather than on the total value including cash?
6. Why can a 10-day historical VaR from one year of data be much noisier than the 1-day one,
   even though it uses 237 windows?
7. A stress test says "−₹57,659" and VaR says "₹9,770". Which one is "right"?
