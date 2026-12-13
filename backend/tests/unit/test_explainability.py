"""Explanations must be exact (they add up to the model output) and must find what was planted."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
import xgboost

from app.explainability import engine as xai
from app.ml import models as m
from app.ml import training
from app.ml.features import FEATURES
from app.ml.validation import walk_forward_folds


@pytest.fixture(scope="module")
def dataset() -> pd.DataFrame:
    """300 days x 8 stocks of independent noise features; the targets depend on known ones:
    vol_21d raises volatility, rsi_14 lowers it, and nothing else matters."""
    rng = np.random.default_rng(5)
    index = pd.MultiIndex.from_product(
        [pd.bdate_range("2024-01-01", periods=300), list("ABCDEFGH")], names=["date", "symbol"]
    )
    frame = pd.DataFrame(
        rng.normal(size=(len(index), len(FEATURES))), index=index, columns=list(FEATURES)
    )
    signal = 0.4 * frame["vol_21d"] - 0.2 * frame["rsi_14"]
    frame[["vol_21d", "ewma_vol"]] += 10  # the naive baselines take their log: keep them positive
    frame["log_fwd_vol"] = -1.4 + signal + rng.normal(0, 0.1, len(frame))
    frame["outperform"] = (signal + rng.normal(0, 0.3, len(frame)) > 0).astype(float)
    return frame


def fitted(dataset: pd.DataFrame, spec: m.TaskSpec, name: str) -> m.Learned:
    candidate = next(c for c in m.candidates(spec) if c.name == name)
    predictor = training.fit_final(dataset, spec, candidate, seed=1).predictor
    assert isinstance(predictor, m.Learned)
    return predictor


MODELS = [
    (m.VOLATILITY, "ridge"),
    (m.VOLATILITY, "xgboost"),
    (m.OUTPERFORM, "logistic_regression"),
    (m.OUTPERFORM, "xgboost"),
]


@pytest.mark.parametrize(("spec", "name"), MODELS)
def test_base_plus_shap_values_reconstruct_every_output(
    dataset: pd.DataFrame, spec: m.TaskSpec, name: str
) -> None:
    predictor = fitted(dataset, spec, name)
    x = dataset[list(FEATURES)].iloc[-200:]
    result = xai.shap_values(predictor, x)
    raw = result.base + result.values.sum(axis=1).to_numpy()
    shown = np.array([xai.to_output(spec.kind, v) for v in raw])
    expected = training.to_prediction(spec, predictor.predict(x))
    np.testing.assert_allclose(shown, expected, rtol=1e-3)


def test_tree_values_match_xgboosts_own_implementation(dataset: pd.DataFrame) -> None:
    predictor = fitted(dataset, m.VOLATILITY, "xgboost")
    x = dataset[list(FEATURES)].iloc[:100]
    native = predictor.estimator.get_booster().predict(
        xgboost.DMatrix(x.to_numpy()), pred_contribs=True
    )
    result = xai.shap_values(predictor, x)
    np.testing.assert_allclose(result.values.to_numpy(), native[:, :-1], atol=1e-5)
    assert result.base == pytest.approx(native[0, -1], abs=1e-5)


def test_linear_values_are_coefficient_times_distance_from_the_mean(dataset: pd.DataFrame) -> None:
    predictor = fitted(dataset, m.VOLATILITY, "ridge")
    x = dataset[list(FEATURES)]
    scaler, ridge = predictor.estimator[0], predictor.estimator[-1]
    by_hand = ridge.coef_ * (x.to_numpy() - x.to_numpy().mean(axis=0)) / scaler.scale_
    result = xai.shap_values(predictor, x)
    np.testing.assert_allclose(result.values.to_numpy(), by_hand, atol=1e-9)
    assert result.base == pytest.approx(dataset["log_fwd_vol"].mean())  # the average output


def test_values_that_do_not_add_up_are_refused(
    dataset: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    predictor = fitted(dataset, m.VOLATILITY, "ridge")
    monkeypatch.setattr(xai, "raw_output", lambda p, x: p.predict(x) + 0.01)
    with pytest.raises(xai.ExplanationError, match="miss the model output"):
        xai.shap_values(predictor, dataset[list(FEATURES)].iloc[:10])


@pytest.mark.parametrize("name", ["ridge", "xgboost"])
def test_global_view_finds_the_planted_features_and_their_direction(
    dataset: pd.DataFrame, name: str
) -> None:
    rows = xai.recent_rows(dataset, days=100)
    assert len(rows) == 100 * 8
    view = xai.global_shap(fitted(dataset, m.VOLATILITY, name), rows)
    ranked = sorted(view["features"], key=lambda f: -view["features"][f]["mean_abs_shap"])
    assert ranked[:2] == ["vol_21d", "rsi_14"]
    assert view["features"]["vol_21d"]["direction"] > 0.9
    assert view["features"]["rsi_14"]["direction"] < -0.9
    assert view["start"] == str(rows.index.get_level_values("date").min().date())
    families = view["groups"]
    assert max(families, key=lambda g: families[g]["mean_abs_shap"]) == "volatility"


def test_permutation_importance_separates_useful_from_useless_features(
    dataset: pd.DataFrame,
) -> None:
    spec = m.VOLATILITY
    days = dataset.index.get_level_values("date").unique()
    folds = walk_forward_folds(days, horizon=20, min_train_days=150, test_days=40)
    evaluation = training.evaluate(dataset, spec, folds, seed=1)
    before = dataset.copy()
    result = xai.permutation_importance(dataset, evaluation, "ridge", seed=1)
    pd.testing.assert_frame_equal(dataset, before)  # shuffles work on copies
    features = result["features"]
    assert features["vol_21d"]["loss_increase"] > features["rsi_14"]["loss_increase"] > 0.05
    assert features["vol_21d"]["folds_helped"] == result["folds"] == len(folds)
    others = [f for f in FEATURES if f not in {"vol_21d", "rsi_14"}]
    assert max(abs(features[f]["loss_increase"]) for f in others) < 0.01
    assert result["groups"]["volatility"]["loss_increase"] == pytest.approx(
        features["vol_21d"]["loss_increase"], rel=0.15
    )
    assert result == xai.permutation_importance(dataset, evaluation, "ridge", seed=1)


def test_local_explanation_multiplies_from_base_to_forecast(dataset: pd.DataFrame) -> None:
    predictor = fitted(dataset, m.VOLATILITY, "xgboost")
    rows = training.latest_rows(dataset)
    reference = xai.recent_rows(dataset)
    explanations = xai.local_explanations(predictor, rows, reference)
    forecasts = training.to_prediction(m.VOLATILITY, predictor.predict(rows[list(FEATURES)]))
    for (_, row), explained, forecast in zip(rows.iterrows(), explanations, forecasts, strict=True):
        product = math.exp(explained["base"])
        for f in explained["features"].values():
            product *= 1 + xai.effect(f["shap"])
        assert product == pytest.approx(forecast, rel=1e-3)
        share = (reference["vol_21d"] <= row["vol_21d"]).mean()
        assert explained["features"]["vol_21d"]["percentile"] == pytest.approx(share)


def test_every_feature_has_exactly_one_family() -> None:
    assert list(xai.FEATURE_GROUPS) and set(xai.FEATURE_GROUPS) == set(FEATURES)
    assert set(xai.FEATURE_GROUPS.values()) == set(xai.GROUP_LABELS)
