# Learning note 07: Why does the model say that? (Milestone 7)

Milestone 6 ended with a deployed model that says "BAJFINANCE: 26.9% volatility over the next 20
days". This milestone answers the obvious next question, *why 26.9%?*, without making the answer
up. An explanation that looks convincing but does not match the model is worse than none.

Three rules:

1. **Exact or not shown.** The parts must add up to the forecast. The code checks this every time
   and raises an error if they miss.
2. **"Used" is not "useful".** What the model leans on and what improves its forecasts are measured
   separately, because they differ.
3. **The model, not the market.** Explanations describe the model. They are not causes.

Read with the code open: `explainability/engine.py` (all the maths), `services/ml_service.py`
(storage and API), `tests/unit/test_explainability.py`.

Numbers below are from the 13 Dec 2026 training run: volatility model v5 (XGBoost), 50 NSE stocks,
prices up to 11 Dec 2026.

---

## 1. SHAP from scratch

Three friends share a taxi along one road. Alone, A would pay ₹100, B ₹150 and C ₹300; together the
ride costs ₹300, because the taxi goes as far as C anyway. What is each person's fair share? Shapley's answer (1953): imagine the friends joining in every
possible order, note how much the fare rises when each one joins, and average over all orders. The
shares always add up to exactly ₹300.

SHAP does this with features as the friends and the forecast as the fare:

```
forecast = base value + shap(feature 1) + shap(feature 2) + ... + shap(feature 20)
```

The **base value** is the model's average output: the forecast it makes knowing nothing about this
stock today.

Twenty features have 20! ≈ 2.4 × 10¹⁸ orderings, so nobody enumerates them. Our two model families
have exact shortcuts:

| Model | Shortcut |
|---|---|
| Ridge, logistic | `coefficient × (value − training mean) / training std`. Nothing else is needed, because a linear model has no interactions |
| XGBoost | **TreeSHAP** walks each tree once, using the number of training rows that reached every branch as the "average" |

Tests check the linear values against the formula by hand, and the tree values against XGBoost's own
separate implementation.

---

## 2. From log units to "+19.5%"

The model predicts the **logarithm** of volatility, so SHAP values add up in log units, which nobody
can read. But adding logs is multiplying:

```
log vol = base + s₁ + s₂ + ...     →     vol = e^base × e^s₁ × e^s₂ × ...
```

So `e^s − 1` is an exact percentage effect. BAJFINANCE on 11 Dec:

| Step | Effect | Running value |
|---|---|---|
| Model average | | 22.1% |
| The stock's own volatility | +19.5% | 26.4% |
| Market conditions and beta | +3.9% | 27.5% |
| Recent returns | −1.5% | 27.0% |
| Trend and drawdown | −0.9% | 26.8% |
| Trading volume | +0.5% | **26.9%** |

Careful: the effects **multiply**. Adding them (19.5 + 3.9 − 1.5 − 0.9 + 0.5 = 21.5) gives the wrong
answer. Across all 50 forecasts, the largest gap between the product and the stored forecast was
0.0001%, which is 32-bit rounding.

For the beat-NIFTY model the additive scale is log-odds, so there the multiplier applies to the
**odds** (p / (1 − p)), not to the probability.

---

## 3. Near-copies share the credit

`vol_21d`, `vol_63d`, `ewma_vol` and `downside_vol_63d` all measure "how jumpy has this stock been
lately". When features carry the same information, SHAP has to split one piece of credit between
them, and the split depends on which one the trees happened to pick.

You can see it in v5: `vol_63d` typically moves the forecast by 5.5% and `ewma_vol` by 4.6%, but
`vol_21d` by only 0.2%. Last month's volatility is obviously relevant! The model simply gets that
information through its near-copies.

That is why the page shows five **families** first. A family's SHAP is the plain sum of its
members', so it stays exact, and moving credit around inside the family does not change it. The 20
individual inputs are one click away.

---

## 4. Used versus useful

Averaging |SHAP| over the last year (12,596 stock-days) shows what the model **uses**.
**Permutation importance** shows what **helps**: take a test quarter the model never saw, shuffle one
input between rows so it becomes noise, and measure how much the error grows.

| Family | Used: typical effect | Helps: added error | Quarters it helped |
|---|---|---|---|
| The stock's own volatility | ±10.5% | +0.0239 | 7 / 7 |
| Market conditions and beta | ±6.6% | +0.0042 | 5 / 7 |
| Trend and drawdown | ±1.6% | +0.0004 | 4 / 7 |
| Recent returns | ±1.3% | −0.0012 | 2 / 7 |
| Trading volume | ±0.9% | +0.0012 | 6 / 7 |

For scale, the model's whole lead over EWMA is 0.3414 − 0.3284 = 0.0130.

* **Volatility clusters.** The stock's own volatility does almost all the work, in every quarter.
  That is the pattern Milestone 6 predicted we would find.
* **Recent returns are used but do not help.** Shuffling them made forecasts slightly *better*.
* **NIFTY's 21-day return** is the third most used input (±4.4%), yet it helped in only 2 of 7
  quarters. The whole market has one value per day, so a year of it is about 250 heavily
  overlapping observations, not 12,500. Trees can easily memorise such "calendar" patterns.

Tempting next step: delete the inputs that do not help. Don't do it from this table. These test
quarters were used to choose the model already; using them again to choose inputs would overfit
them. That needs a *nested* walk-forward (inner folds to choose, outer folds to judge).

Two details in the code:

* A family is shuffled **together**. Shuffling `vol_21d` alone barely hurts, because `vol_63d`
  still carries the information, so one by one every near-copy looks useless.
* Each quarter uses **the model trained before that quarter**. Shuffling inputs on training data
  would reward memorising.

---

## 5. Explaining a model that failed

The beat-NIFTY model (log loss 0.6962 vs 0.6932) failed the deploy rule again. Its page shows the
overall view with a warning, and no per-stock explanation: an explanation would reveal, and lend
credibility to, a forecast we decided not to publish.

Its table is worth reading anyway. The inputs move the odds by up to ±7.9%, so SHAP alone suggests a
model full of insight. Yet shuffling a whole family adds at most 0.0014 to the loss, less than the
0.0030 by which the model *loses* to always saying the base rate. **SHAP will happily explain a model
that knows nothing.** Check validation first, explanations second.

---

## 6. What SHAP does not tell you

* **Causes.** "High beta raises the forecast" means the model learned that association.
* **What would happen if.** The effect of beta is measured at today's values of everything else.
* **Whether the forecast is right.** A wrong forecast has an equally exact explanation.

---

## 7. How it is built

* **Storage.** Each forecast row (`ml_predictions.explanation`, JSONB) stores the base, the output
  and every input's value, SHAP and percentile, written together with the forecast. So the
  explanation always belongs to the forecast next to it, even after a retrain. The overall view is
  stored in `ml_models.metrics.explanation` and in the MLflow `summary.json`.
* **Percentile** ("above 90% of last year") compares an input with all stock-days of the last year,
  so "high" has a definition.
* **Old rows say so.** Models and forecasts from before this milestone return "retrain it" or
  "the next forecast run adds one", not an empty chart.
* **API.** `GET /ml/models/{id}/explanation` and `GET /ml/explanations/{task}/{symbol}`.

---

## Self-check questions

1. In the taxi example, a group's fare is its farthest member's. Average over the 6 joining orders:
   what does each friend pay? (Check that the shares add up to ₹300.)
2. RELIANCE: base 22.1%; own volatility +14.2%, market −2.3%, returns −1.6%, trend −1.3%, volume
   +0.5%. Compute the forecast. What would you get by adding the effects, and why is that wrong?
3. You add `vol_22d` to the features. What happens to the SHAP of `vol_21d`, to the family total, and
   to the permutation importance of `vol_21d` on its own?
4. An input has large SHAP and negative permutation importance. Give two possible reasons.
5. Someone says: "the model proves that falling markets cause volatility". What does the
   `mkt_ret_21d` row actually show?
