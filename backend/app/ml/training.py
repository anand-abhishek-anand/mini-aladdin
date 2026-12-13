"""Walk-forward evaluation and the final fit (pure: no database, no MLflow).

The service decides what to do with the result (log it, register it, deploy it or not).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from app.ml import models as m
from app.ml.features import FEATURES
from app.ml.validation import Fold


@dataclass(frozen=True)
class FoldScore:
    fold: int
    metrics: dict[str, float]


@dataclass(frozen=True)
class CandidateResult:
    candidate: m.Candidate
    folds: list[FoldScore]
    mean: dict[str, float]

    @property
    def primary(self) -> float:
        return next(iter(self.mean.values()))


@dataclass
class Evaluation:
    spec: m.TaskSpec
    folds: list[Fold]
    results: list[CandidateResult]
    test_rows: int
    # Out-of-sample predictions of every candidate (date, symbol, fold, y_true, <candidate>...).
    predictions: pd.DataFrame = field(repr=False)
    # The models fitted in each fold, per candidate (for permutation importance on its test block).
    fitted: dict[str, list[m.Predictor]] = field(default_factory=dict, repr=False)

    def result(self, name: str) -> CandidateResult:
        return next(r for r in self.results if r.candidate.name == name)

    @property
    def best_baseline(self) -> CandidateResult:
        return min((r for r in self.results if r.candidate.is_baseline), key=lambda r: r.primary)

    def beats_on_mean(self, name: str) -> bool:
        return self.result(name).primary < self.best_baseline.primary

    def wins_majority(self, name: str) -> bool:
        """Beat the best baseline in more than half of the folds (3 of 6 is not enough)."""
        return 2 * self.folds_won(name) > len(self.folds)

    def passes(self, name: str) -> bool:
        """The deploy rule: lower mean loss than the best baseline AND better in most folds.

        The mean alone can be carried by one unusual quarter; the majority alone ignores how
        much better or worse each quarter was. Requiring both asks for an edge that is real
        on average and shows up consistently.
        """
        return self.beats_on_mean(name) and self.wins_majority(name)

    @property
    def best_model(self) -> CandidateResult:
        """The learned candidate to keep: the lowest mean loss among those that pass the deploy
        rule, or, if none passes, the lowest mean loss overall (stored, never deployed)."""
        learned = [r for r in self.results if not r.candidate.is_baseline]
        passing = [r for r in learned if self.passes(r.candidate.name)]
        return min(passing or learned, key=lambda r: r.primary)

    @property
    def beats_baseline(self) -> bool:
        """Whether the chosen model passes the deploy rule (see `passes`)."""
        return self.passes(self.best_model.candidate.name)

    def folds_won(self, name: str) -> int:
        """Folds in which the candidate beat the best baseline (a consistency check)."""
        mine = self.result(name).folds
        base = self.best_baseline.folds
        key = self.spec.primary_metric
        return sum(a.metrics[key] < b.metrics[key] for a, b in zip(mine, base, strict=True))


def labelled(dataset: pd.DataFrame, spec: m.TaskSpec) -> pd.DataFrame:
    return dataset[dataset[spec.target].notna()]


def _between(frame: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    days = frame.index.get_level_values("date")
    return frame[(days >= pd.Timestamp(start)) & (days <= pd.Timestamp(end))]


def evaluate(dataset: pd.DataFrame, spec: m.TaskSpec, folds: list[Fold], seed: int) -> Evaluation:
    rows = labelled(dataset, spec)
    features = list(FEATURES)
    cands = m.candidates(spec)
    scores: dict[str, list[FoldScore]] = {c.name: [] for c in cands}
    fitted: dict[str, list[m.Predictor]] = {c.name: [] for c in cands}
    oos: list[pd.DataFrame] = []
    for fold in folds:
        train = _between(rows, fold.train_start, fold.train_end)
        test = _between(rows, fold.test_start, fold.test_end)
        y_train, y_test = train[spec.target], test[spec.target].to_numpy(dtype=float)
        block = pd.DataFrame({"fold": fold.number, "y_true": y_test}, index=test.index)
        for cand in cands:
            predictor = m.build(cand, spec, seed).fit(train[features], y_train)
            fitted[cand.name].append(predictor)
            y_pred = predictor.predict(test[features])
            scores[cand.name].append(FoldScore(fold.number, m.score(spec, y_test, y_pred)))
            block[cand.name] = y_pred
        oos.append(block)

    results = []
    for cand in cands:
        fold_scores = scores[cand.name]
        keys = fold_scores[0].metrics.keys()
        mean = {
            k: float(np.nanmean([f.metrics[k] for f in fold_scores]))
            if not all(math.isnan(f.metrics[k]) for f in fold_scores)
            else math.nan
            for k in keys
        }
        results.append(CandidateResult(cand, fold_scores, mean))
    predictions = pd.concat(oos) if oos else pd.DataFrame()
    return Evaluation(spec, folds, results, len(predictions), predictions, fitted)


@dataclass(frozen=True)
class FinalModel:
    candidate: m.Candidate
    predictor: m.Predictor
    train_start: date
    train_end: date
    rows: int


def fit_final(
    dataset: pd.DataFrame, spec: m.TaskSpec, candidate: m.Candidate, seed: int
) -> FinalModel:
    """Refit the chosen candidate on every labelled row: the model that will make forecasts."""
    rows = labelled(dataset, spec)
    days = rows.index.get_level_values("date")
    predictor = m.build(candidate, spec, seed).fit(rows[list(FEATURES)], rows[spec.target])
    return FinalModel(candidate, predictor, days.min().date(), days.max().date(), len(rows))


def latest_rows(dataset: pd.DataFrame) -> pd.DataFrame:
    """Feature rows of the most recent trading day: what the deployed model forecasts from."""
    days = dataset.index.get_level_values("date")
    return dataset[days == days.max()]


def to_prediction(spec: m.TaskSpec, raw: np.ndarray) -> np.ndarray:
    """Model output in the units shown to people (probability, or annualised volatility)."""
    if spec.kind is m.TaskKind.REGRESSION:
        return np.asarray(np.exp(raw), dtype=float)
    return np.asarray(np.clip(raw, 0.0, 1.0), dtype=float)
