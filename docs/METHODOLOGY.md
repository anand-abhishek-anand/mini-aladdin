# Methodology

What each number means and what it assumes. The learning notes explain the reasons with examples; every
result and report also carries its own method and limitations.

| Subject | Method | Main assumptions and limits | Note |
|---|---|---|---|
| Prices | Yahoo Finance end-of-day bars, validated; suspicious ones are rejected and shown | Unofficial and delayed. A gap stays a gap: it is never filled in | [02](learning/02-market-data.md) |
| Holdings and profit | Replay of the transaction ledger, average-cost method | Not the first-in-first-out method of Indian tax law, so not usable for a tax return | [03](learning/03-portfolio-ledger-auth.md) |
| Time-weighted return | Daily returns, chained: r = (V_t − F_t) / V_(t−1) − 1 | Deposits arrive at the close, except on the first day and when larger than the portfolio | [04](learning/04-valuation-analytics.md) |
| Money-weighted return | The yearly rate that makes all cash flows worth zero today (XIRR, actual/365) | Not given as a yearly rate below one year | [04](learning/04-valuation-analytics.md) |
| Volatility, Sharpe, Sortino | Daily returns, scaled by √252; risk-free rate 6.5% a year (setting) | Assumes days are independent | [04](learning/04-valuation-analytics.md) |
| Beta and alpha | Against the portfolio's index | Indices exclude dividends, so a portfolio that receives them has a small head start | [04](learning/04-valuation-analytics.md) |
| Value at Risk, CVaR | Three models side by side: historical, normal, Monte Carlo (normal or Student-t) | Today's holdings held unchanged. VaR is a threshold, not the worst case | [05](learning/05-risk.md) |
| Stress tests | Instant shocks: stock, else sector, else market × beta | No probability is attached. Rate scenarios are illustrative | [05](learning/05-risk.md) |
| Forecasts | Will a stock beat NIFTY over 5 days, and its 20-day volatility; a model is used only if it beats the best simple rule in walk-forward tests | Most price forecasts fail that test, and the app then shows none | [06](learning/06-ml.md) |
| Explanations | SHAP values that add up to the model's output exactly | They explain the model, not the market | [07](learning/07-explainability.md) |
| Optimisation | Minimum variance, risk parity, maximum Sharpe, with limits; shrunk returns and covariance; tested every quarter on unseen data after costs | Expected returns are barely measurable. The list of stocks was chosen today, which flatters every test | [08](learning/08-optimisation.md) |
| Assistant | The model chooses calculations and explains them; every number is checked against the results | The check finds invented numbers, not a right number with a wrong label | [09](learning/09-ai-assistant.md) |

Three rules hold everywhere:

1. **Refuse, do not guess.** Missing prices or too little history give an error that names the cause.
2. **No look-ahead.** A figure for a day uses only what was known at that day's close.
3. **Synthetic data says so** on every page and in every report.
