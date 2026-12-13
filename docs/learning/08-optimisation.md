# Learning note 08: Portfolio optimisation, and why not to trust it (Milestone 8)

You hold five stocks. How else could the same money be spread, and would that have been better?
The first half is a solved maths problem. The second half is the honest part, and it is where most
optimisers disappoint.

Three rules:

1. **Limits are kept exactly, or the run is refused with a reason.** No quiet "best effort".
2. **Show the inputs and how uncertain they are.** The weights are only as good as those.
3. **Test on unseen data, after costs, against doing nothing clever.**

Read with the code open: `engines/optimization/estimates.py`, `optimizer.py`, `backtest.py` (all the
maths), `services/optimization_service.py` (data and storage),
`tests/unit/test_optimization_engine.py`.

Numbers below are from runs on 13 Dec 2026 with NSE prices up to 11 Dec 2026.

---

## 1. Why mixing stocks helps

Two stocks with volatilities σ₁, σ₂ and correlation ρ:

```
variance = w₁²σ₁² + w₂²σ₂² + 2 w₁ w₂ ρ σ₁ σ₂
```

Return averages; risk does not. Unless ρ = 1, the mix is calmer than the average of its parts. With
many stocks this becomes `w' Σ w`, where Σ is the covariance matrix.

For two stocks, calculus gives the calmest mix directly, and a test checks our solver against it:

```
w₁ = (σ₂² − ρσ₁σ₂) / (σ₁² + σ₂² − 2ρσ₁σ₂)
```

---

## 2. Four ways to choose weights

| Method | Idea | Needs |
|---|---|---|
| **Equal weight** | 1/N each | nothing |
| **Minimum variance** | smallest `w'Σw` | covariance |
| **Risk parity** | every stock causes the same share of the risk | covariance |
| **Maximum Sharpe** | largest (return − risk-free) / volatility | covariance **and expected returns** |

Going down the table, each method trusts more estimates. Remember that for section 6.

**Share of risk.** Stock i's share is `wᵢ (Σw)ᵢ / w'Σw`. The shares add up to 100%. A 10% position in
a wild stock can be 20% of the risk; the page shows both columns.

**Efficient frontier.** For every expected return, the calmest portfolio that reaches it. The left
end is minimum variance. Asking for a target return is the same as picking a point on this line, so
there is no separate "mean-variance" button.

---

## 3. Limits, and why the solver cannot get stuck

Weights are at least 0 and add up to 100%, always (no short selling, no borrowing). You can add a
cap per stock, a minimum per stock, a cap per sector and a turnover limit.

Variance is bowl-shaped and every limit is a flat wall. A bowl cut by flat walls has **one** lowest
point: this is a *convex* problem. The solver (Clarabel) finds that point or proves that nothing
satisfies the walls. Compare a neural network, where the answer depends on the starting point.

Two tricks are worth knowing:

* **Turnover** is `½ Σ |wᵢ − todayᵢ|`. The absolute value has a corner, so we add a helper variable
  per stock, `tᵢ ≥ wᵢ − todayᵢ` and `tᵢ ≥ todayᵢ − wᵢ`, and limit the sum of the `tᵢ`. One corner
  becomes two flat walls.
* **Sharpe** is a ratio, which is not convex. But a ratio does not change when you scale the weights.
  So fix the excess return at 1, minimise the variance, and scale the result back to 100%.

**Impossible limits** are explained before solving: *"5 stocks capped at 10% each can hold at most 50%
of the money, not 100%. Raise the cap to at least 20% or add stocks."*

**No good answer** is also an answer. When no allowed mix is expected to beat the risk-free rate, the
maximum Sharpe ratio has no meaning, and the page says so instead of showing weights.

If a limit rules out 1/N or exact risk parity, you get the allowed portfolio that would move most
like it (smallest tracking error), marked "Adjusted to fit your limits".

---

## 4. The inputs are the weak point

An optimiser puts the most money where an estimate looks best, which is often where it is most
*wrong*. Michaud called optimisers "estimation-error maximisers" in 1989.

**How well do we know an average return?** Its standard error is `volatility / √years`. With 24%
volatility and 2 years, that is ±17 percentage points. Daily data does not help: only more *years* do.
In our run TCS averaged −17.4% a year, ± 18.5%.

Volatility is different: more observations do help, so two years of daily data pin it down well. That
is why the covariance-only methods stand on firmer ground.

So both inputs are **shrunk** towards something boring:

* **Expected returns** (James-Stein, Jorion's version): pull each average towards the group's average.
  The noisier the data, the stronger the pull. In our run it was 67%: TCS went from −17.4% to −6.0%.
* **Covariance** (Ledoit-Wolf): blend the sample matrix with a plain diagonal one. This also fixes a
  hard failure. With 30 stocks and 20 days the sample matrix is *singular*: some mix appears to have
  zero risk, and the optimiser would put everything there.

---

## 5. A test that cannot cheat

A chart of "today's optimal weights, applied to the last three years" always looks brilliant, because
the weights were chosen knowing those three years. The walk-forward test does it properly:

```
|---- learn (504 days) ----|-- hold 63 --|
              |---- learn (504 days) ----|-- hold 63 --|
```

Every quarter: estimate from the past window only, choose weights, pay for the trades, hold. Between
rebalances the weights **drift**, because winners grow. A test changes all returns after a date and
checks that no earlier weight moves.

Costs default to 0.15% of every rupee bought or sold: securities transaction tax is 0.1% on each side
of a delivery trade, and the rest approximates stamp duty, charges and the spread. Taxes on gains are
not included.

Two honest footnotes the code counts and shows:

* Drift can push a stock past its cap by more than the turnover limit allows you to fix. The cap wins,
  and the page says how many quarters that happened.
* When maximum Sharpe has no answer in a quarter, minimum variance is used, and counted.

---

## 6. What happened

45 stocks, cap 10%, learning from 1 year, tested from Dec 2022 to Dec 2026 (16 quarters):

| | Return a year | Promised | Volatility | Promised | Sharpe | Turnover a quarter |
|---|---|---|---|---|---|---|
| Equal weight | **15.9%** | 17.6% | 13.0% | 12.6% | 0.71 ± 0.51 | 3.9% |
| Risk parity | 14.5% | 17.0% | 11.9% | 11.3% | 0.67 ± 0.51 | 5.7% |
| Minimum variance | 10.4% | 16.1% | **10.7%** | 9.4% | 0.39 ± 0.51 | 21.6% |
| Maximum Sharpe | 8.9% | **24.9%** | 13.4% | 12.1% | 0.23 ± 0.51 | 40.6% |
| NIFTY 50 (no dividends) | 8.8% | | 12.9% | | 0.23 ± 0.51 | |

Read it slowly:

* **Maximum Sharpe promised the most and broke the promise by the most**: 24.9% promised, 8.9%
  delivered. It used the least reliable input and traded the most.
* **Minimum variance did its job.** It aimed for low volatility and delivered the lowest. It still took
  more risk than promised, as every method did.
* **The simplest rule came first.** DeMiguel, Garlappi and Uppal (2009) found the same: 1/N is very
  hard to beat out of sample.

**Is the ranking luck?** Every Sharpe has an error of ± 0.51, so it is tempting to say "the ranges
overlap, nothing is proven". That is a common mistake. The strategies hold the same stocks and rise
and fall together (correlation about 0.9), so most of that error is *shared* and cancels when you
subtract one from the other. Resampling blocks of weeks from this run (a bootstrap, done once for this
note) gives:

| Equal weight minus... | Sharpe difference |
|---|---|
| Maximum Sharpe | 0.50 ± 0.18 |
| Minimum variance | 0.33 ± 0.26 |
| Risk parity | 0.05 ± 0.07 |

So in this run equal weight beat maximum Sharpe by more than noise, while the other two gaps are not
clear.

Two things still stop us from celebrating:

* **The stock list was chosen today.** These companies are in the NIFTY 50 partly because they did
  well. Equal weight over known survivors beats the index almost by construction.
* **Other settings, other winner.** With 8 stocks and a 2-year window, maximum Sharpe came *first*
  (ahead by 0.18 ± 0.20, which is noise). If you keep changing the settings until one method wins, you
  have learned about your patience, not about the market.

---

## 7. How it is built

* **Data.** Adjusted closes on days when every stock has a price. A gap becomes one larger move; it is
  never filled in. A stock with too little history stops the run by name. Today's half-finished bar is
  not used before 18:00 IST.
* **Cash** is left alone. Weights are shares of the invested part.
* **Storage.** One `optimization_results` row per method, sharing a `run_group`, with limits, inputs
  and weights. The equal-weight row also keeps the whole report, so an old run reopens exactly as it
  was.
* **API.** `POST /portfolios/{id}/optimization`, plus `/universe`, `/latest` and `/runs`. Only the
  owner can see them.

---

## Self-check questions

1. σ₁ = 20%, σ₂ = 30%, ρ = 0.25. Compute the minimum-variance weights and the resulting volatility.
   Is it below 20%? Why can it be?
2. For the same two stocks, what are the risk-parity weights? (With two stocks ρ cancels out.)
3. A stock has 30% volatility. How many years of data would give its average return a standard error
   of 3 percentage points? What does that say about maximum Sharpe?
4. You set a 15% cap on 6 stocks. What happens, and what is the smallest cap that works?
5. Today you hold A 60%, B 40%. The new weights are A 45%, B 35%, C 20%. What is the one-way turnover,
   and the cost on ₹1,00,000 at 0.15% per trade?
6. Maximum Sharpe beat equal weight in one run: 0.21 ± 0.59 against 0.04 ± 0.59. Why is comparing
   those two ranges the wrong test, and what should you compute instead?
7. Why would testing today's weights on the last three years be unfair, even with costs included?
