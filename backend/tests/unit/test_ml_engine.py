"""ML engine: no look-ahead in features, correct labels, purged walk-forward folds, honest
scoring, and a validation harness that would expose leakage if there were any."""

from __future__ import annotations

import itertools
import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.core.errors import InsufficientDataError
from app.ml import models as m
from app.ml import training
from app.ml.features import FEATURES, Targets, build_dataset, feature_panels, target_panels
from app.ml.validation import walk_forward_folds

SYMBOLS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]


def synthetic_market(
    days: int = 700, seed: int = 7
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """A one-factor market: each stock = beta x market + its own noise, each with its own vol."""
    rng = np.random.default_rng(seed)
    calendar = pd.bdate_range("2022-01-03", periods=days)
    mkt = rng.normal(0.0003, 0.01, days)
    market = pd.Series(20000 * np.exp(np.cumsum(mkt)), index=calendar)
    prices, volumes = {}, {}
    for i, symbol in enumerate(SYMBOLS):
        beta, own = 0.6 + 0.2 * i, 0.006 + 0.003 * i
        r = beta * mkt + rng.normal(0, own, days)
        prices[symbol] = 100 * (i + 1) * np.exp(np.cumsum(r))
        volumes[symbol] = rng.integers(500_000, 2_000_000, days).astype(float)
    return pd.DataFrame(prices, index=calendar), pd.DataFrame(volumes, index=calendar), market


@pytest.fixture(scope="module")
def market_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    return synthetic_market()


@pytest.fixture(scope="module")
def dataset(market_data: tuple[pd.DataFrame, pd.DataFrame, pd.Series]) -> pd.DataFrame:
    return build_dataset(*market_data)


# ---------------------------------------------------------------- features: no look-ahead
@pytest.mark.parametrize("cut", [300, 420, 699])
def test_features_at_t_use_only_data_up_to_t(
    market_data: tuple[pd.DataFrame, pd.DataFrame, pd.Series], cut: int
) -> None:
    """Truncating the history at t, or scrambling everything after t, changes no feature at t."""
    prices, volumes, market = market_data
    t = market.index[cut - 1]
    full = feature_panels(prices, volumes, market)
    truncated = feature_panels(prices.iloc[:cut], volumes.iloc[:cut], market.iloc[:cut])
    scrambled_prices = prices.copy()
    scrambled_prices.iloc[cut:] *= 3.0  # a huge "future" move
    scrambled_market = market.copy()
    scrambled_market.iloc[cut:] *= 0.5
    scrambled = feature_panels(scrambled_prices, volumes, scrambled_market)
    for name in FEATURES:
        expected = full[name].loc[t]
        pd.testing.assert_series_equal(truncated[name].loc[t], expected, check_names=False)
        pd.testing.assert_series_equal(scrambled[name].loc[t], expected, check_names=False)


def test_feature_values_match_hand_calculations(
    market_data: tuple[pd.DataFrame, pd.DataFrame, pd.Series],
) -> None:
    prices, volumes, market = market_data
    panels = feature_panels(prices, volumes, market)
    t = 500
    p = prices["CCC"].to_numpy()
    r = np.diff(np.log(p))  # r[k] is the return into day k+1
    mr = np.diff(np.log(market.to_numpy()))
    day = prices.index[t]
    assert panels["ret_5d"].loc[day, "CCC"] == pytest.approx(r[t - 5 : t].sum())
    assert panels["rel_ret_21d"].loc[day, "CCC"] == pytest.approx(
        r[t - 21 : t].sum() - mr[t - 21 : t].sum()
    )
    assert panels["vol_21d"].loc[day, "CCC"] == pytest.approx(
        np.std(r[t - 21 : t], ddof=1) * math.sqrt(252)
    )
    window = r[t - 63 : t]
    beta = np.cov(window, mr[t - 63 : t], ddof=1)[0, 1] / np.var(mr[t - 63 : t], ddof=1)
    assert panels["beta_63d"].loc[day, "CCC"] == pytest.approx(beta)
    assert panels["drawdown_252d"].loc[day, "CCC"] == pytest.approx(
        p[t] / p[t - 251 : t + 1].max() - 1
    )


def test_labels_describe_the_next_h_days(
    market_data: tuple[pd.DataFrame, pd.DataFrame, pd.Series],
) -> None:
    prices, _, market = market_data
    labels = target_panels(prices, market, Targets())
    t = 400
    r = np.diff(np.log(prices["BBB"].to_numpy()))
    mr = np.diff(np.log(market.to_numpy()))
    day = prices.index[t]
    relative = r[t : t + 5].sum() - mr[t : t + 5].sum()  # returns into days t+1 .. t+5
    assert labels["fwd_rel_return"].loc[day, "BBB"] == pytest.approx(relative)
    assert labels["outperform"].loc[day, "BBB"] == float(relative > 0)
    assert labels["fwd_vol"].loc[day, "BBB"] == pytest.approx(
        np.std(r[t : t + 20], ddof=1) * math.sqrt(252)
    )
    # The last 5 / 20 days have no future yet: unlabelled, never guessed.
    assert labels["outperform"]["BBB"].iloc[-5:].isna().all()
    assert labels["fwd_vol"]["BBB"].iloc[-20:].isna().all()
    assert labels["fwd_vol"]["BBB"].iloc[-21:-20].notna().all()


def test_dataset_rows_have_complete_features_and_keep_unlabelled_latest_day(
    dataset: pd.DataFrame,
) -> None:
    assert not dataset[list(FEATURES)].isna().any().any()
    latest = training.latest_rows(dataset)
    assert set(latest.index.get_level_values("symbol")) == set(SYMBOLS)
    assert latest["outperform"].isna().all()  # we predict these
    # The first feature row needs a full year of history (252-day drawdown window).
    first = dataset.index.get_level_values("date").min()
    assert first == pd.bdate_range("2022-01-03", periods=700)[251]


# ---------------------------------------------------------------- walk-forward folds
def test_walk_forward_folds_are_ordered_purged_and_expanding() -> None:
    days = pd.bdate_range("2023-01-02", periods=400)
    folds = walk_forward_folds(days, horizon=5, min_train_days=200, test_days=50)
    assert [f.number for f in folds] == [1, 2, 3]  # starts at 205, 255, 305; 355+50 > 400
    position = {d.date(): i for i, d in enumerate(days)}
    for fold in folds:
        assert fold.train_start == days[0].date()  # expanding window
        # Purge: the last training label (h days after train_end) ends before the test block.
        assert position[fold.train_end] + 5 < position[fold.test_start]
        assert position[fold.test_start] - position[fold.train_end] == 6
        assert fold.test_days == 50
    for earlier, later in itertools.pairwise(folds):
        assert earlier.test_end < later.test_start  # test blocks never overlap
        assert later.train_days == earlier.train_days + 50
        assert later.train_end > earlier.test_start  # earlier test data joins later training
    assert folds[0].train_days == 200


def test_too_little_history_is_refused() -> None:
    days = pd.bdate_range("2023-01-02", periods=100)
    with pytest.raises(InsufficientDataError) as err:
        walk_forward_folds(days, horizon=20, min_train_days=80, test_days=10)
    assert err.value.code == "INSUFFICIENT_HISTORY"
    assert "110" in err.value.message


# ---------------------------------------------------------------- scoring and baselines
def test_scores_on_known_values() -> None:
    y = np.array([0.0, 1.0, 1.0, 0.0])
    s = m.score(m.OUTPERFORM, y, np.full(4, 0.5))
    assert s["log_loss"] == pytest.approx(math.log(2))  # a coin flip
    assert s["brier"] == pytest.approx(0.25)
    assert s["auc"] == pytest.approx(0.5)
    perfect = m.score(m.OUTPERFORM, y, np.array([0.1, 0.9, 0.8, 0.2]))
    assert perfect["auc"] == 1.0
    assert perfect["accuracy"] == 1.0
    assert next(iter(s)) == m.OUTPERFORM.primary_metric

    log_vol = np.log(np.array([0.2, 0.3]))
    r = m.score(m.VOLATILITY, log_vol, log_vol + 0.1)
    assert r["rmse_log_vol"] == pytest.approx(0.1)
    assert r["bias_log_vol"] == pytest.approx(0.1)
    assert r["mae_vol"] == pytest.approx(np.mean(np.exp(log_vol) * (math.exp(0.1) - 1)))


def test_baselines_need_no_learning() -> None:
    x = pd.DataFrame({"vol_21d": [0.2, 0.4], "ewma_vol": [0.25, 0.3]})
    rate = m.BaseRate().fit(x, pd.Series([1.0, 1.0, 0.0, 1.0]))
    assert list(rate.predict(x)) == [0.75, 0.75]
    assert list(m.Persistence("vol_21d").predict(x)) == pytest.approx(list(np.log([0.2, 0.4])))
    names = {c.name for c in m.candidates(m.VOLATILITY) if c.is_baseline}
    assert names == {"persistence_21d", "ewma"}


# ---------------------------------------------------------------- the leakage tests
def _folds(dataset: pd.DataFrame, spec: m.TaskSpec) -> list:  # type: ignore[type-arg]
    days = training.labelled(dataset, spec).index.get_level_values("date").unique()
    return walk_forward_folds(days, horizon=spec.horizon, min_train_days=200, test_days=60)


def test_shifted_target_as_a_feature_is_caught_by_validation(dataset: pd.DataFrame) -> None:
    """If a feature secretly contained the future (the label shifted back in time), walk-forward
    scores would be implausibly good. Real features score near a coin flip on random-walk prices,
    so a result like this is the alarm bell for look-ahead."""
    leaky = dataset.copy()
    leaky["ret_1d"] = leaky["fwd_rel_return"].fillna(0.0)  # tomorrow's answer, in today's row
    spec = m.OUTPERFORM
    folds = _folds(leaky, spec)
    leak = training.evaluate(leaky, spec, folds, seed=1)
    honest = training.evaluate(dataset, spec, folds, seed=1)
    assert leak.result("xgboost").mean["auc"] > 0.95
    assert leak.beats_baseline
    assert honest.result("xgboost").mean["auc"] < 0.6
    assert not honest.beats_baseline  # random-walk returns: nothing to learn


def test_purge_gap_matters(dataset: pd.DataFrame) -> None:
    """Every training label must end before its test block starts."""
    spec = m.VOLATILITY
    days = list(training.labelled(dataset, spec).index.get_level_values("date").unique())
    for fold in _folds(dataset, spec):
        last_train = days.index(pd.Timestamp(fold.train_end))
        first_test = days.index(pd.Timestamp(fold.test_start))
        assert last_train + spec.horizon < first_test


def test_learned_volatility_beats_last_months_volatility(
    dataset: pd.DataFrame,
) -> None:
    """Each stock has its own constant volatility: a 63-day estimate is less noisy than the
    last month's, so a learned model beats "last month's volatility". (EWMA, a smoother
    estimate, is a tougher baseline: whether a model beats it is data-dependent.)"""
    spec = m.VOLATILITY
    evaluation = training.evaluate(dataset, spec, _folds(dataset, spec), seed=1)
    assert evaluation.best_model.primary < evaluation.result("persistence_21d").primary
    assert evaluation.best_baseline.candidate.name == "ewma"
    for result in evaluation.results:
        assert len(result.folds) == len(evaluation.folds)
    oos = evaluation.predictions
    assert set(oos.columns) >= {"fold", "y_true", "ridge", "xgboost", "ewma"}
    assert len(oos) == evaluation.test_rows


def test_final_fit_uses_every_labelled_row_and_is_reproducible(dataset: pd.DataFrame) -> None:
    spec = m.VOLATILITY
    cand = next(c for c in m.candidates(spec) if c.name == "xgboost")
    a = training.fit_final(dataset, spec, cand, seed=3)
    b = training.fit_final(dataset, spec, cand, seed=3)
    assert a.rows == len(training.labelled(dataset, spec))
    latest = training.latest_rows(dataset)[list(FEATURES)]
    np.testing.assert_array_equal(a.predictor.predict(latest), b.predictor.predict(latest))
    vols = training.to_prediction(spec, a.predictor.predict(latest))
    assert ((vols > 0.01) & (vols < 2)).all()
    assert a.train_end < date(2025, 1, 1)


def _fake_evaluation(scores: dict[str, list[float]]) -> training.Evaluation:
    """An evaluation with given per-fold RMSEs (volatility task: two baselines, two models)."""
    cands = {c.name: c for c in m.candidates(m.VOLATILITY)}
    results = [
        training.CandidateResult(
            cands[name],
            [training.FoldScore(i + 1, {"rmse_log_vol": v}) for i, v in enumerate(values)],
            {"rmse_log_vol": float(np.mean(values))},
        )
        for name, values in scores.items()
    ]
    days = pd.bdate_range("2024-01-01", periods=400)
    folds = walk_forward_folds(days, horizon=20, min_train_days=60, test_days=50)[
        : len(next(iter(scores.values())))
    ]
    return training.Evaluation(m.VOLATILITY, folds, results, 0, pd.DataFrame())


def test_deploy_rule_needs_a_lower_mean_and_a_majority_of_folds() -> None:
    base = [0.30, 0.33, 0.30, 0.43, 0.37, 0.33]  # EWMA-like: one bad quarter (fold 4)
    evaluation = _fake_evaluation(
        {
            "persistence_21d": [0.40] * 6,
            "ewma": base,
            # Wins on mean thanks to fold 4 alone, beats EWMA in only 3 of 6 folds.
            "ridge": [0.31, 0.36, 0.31, 0.37, 0.36, 0.29],
            # Slightly worse mean than ridge, but better than EWMA in 4 of 6 folds.
            "xgboost": [0.29, 0.37, 0.28, 0.38, 0.38, 0.31],
        }
    )
    assert evaluation.beats_on_mean("ridge") and not evaluation.wins_majority("ridge")
    assert evaluation.folds_won("ridge") == 3
    assert evaluation.passes("xgboost")
    # The rule picks the best model that passes: XGBoost, not the lower-mean Ridge.
    assert evaluation.best_model.candidate.name == "xgboost"
    assert evaluation.beats_baseline

    fragile = _fake_evaluation(
        {
            "persistence_21d": [0.40] * 6,
            "ewma": base,
            "ridge": [0.31, 0.36, 0.31, 0.37, 0.36, 0.29],
            "xgboost": [0.31, 0.36, 0.31, 0.40, 0.38, 0.34],
        }
    )
    assert not fragile.beats_baseline  # nobody wins most quarters: not deployed
    assert fragile.best_model.candidate.name == "ridge"  # still recorded, lowest mean
