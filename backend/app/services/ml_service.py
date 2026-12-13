"""ML service: train and validate models, log them to MLflow, deploy or not, store forecasts.

Flow of one training run (per task):

    prices (DB) -> features + labels -> walk-forward folds -> score every candidate on unseen
    blocks -> best learned model vs best naive baseline -> refit on all data -> MLflow (run +
    registered version) -> ml_models row -> DEPLOYED only if it beat the baseline -> forecasts

Predictions are about stocks, not portfolios, so they are shared by every signed-in user.
"""

from __future__ import annotations

import logging
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import InsufficientDataError, NotFoundError
from app.core.logging import request_id_ctx
from app.engines.market_data.calendar import expected_latest_trading_day
from app.explainability import engine as xai
from app.ml import models as m
from app.ml import training
from app.ml.features import FEATURE_DESCRIPTIONS, FEATURES, build_dataset
from app.ml.tracking import Tracker
from app.ml.validation import walk_forward_folds
from app.models import AuditLog, Instrument, MLModel, MLPrediction
from app.models.enums import MLModelStatus
from app.repositories import market_repository as market_repo
from app.repositories import ml_repository as repo
from app.schemas.ml import (
    CandidateScore,
    FeatureContribution,
    FeatureImportance,
    FoldOut,
    GlobalExplanation,
    GroupContribution,
    GroupImportance,
    LocalExplanation,
    MLModelDetail,
    MLModelSummary,
    PredictionRow,
    TaskPredictions,
    TrainingOutcome,
)

logger = logging.getLogger(__name__)

BENCHMARK = "NIFTY50"
MIN_STOCKS = 5
DEPLOY_RULE = (
    "Deployed only if the model has a lower mean out-of-sample loss than the best naive "
    "baseline AND a lower loss in more than half of the walk-forward test blocks."
)

ASSUMPTIONS = [
    "Features use only prices up to the close of the forecast date (no look-ahead).",
    "One pooled model for all stocks: it learns patterns shared across stocks, not one per stock.",
    "Validated walk-forward: trained on the past, tested on the following quarter, repeated.",
    "Prices are Yahoo Finance adjusted closes (dividends included), unofficial end-of-day data.",
]
LIMITATIONS = [
    "Past relationships between features and outcomes can break down (regime changes).",
    "Five years of history covers few market regimes; the folds are few and correlated.",
    "Stocks in today's universe survived to today (survivorship bias).",
    "Transaction costs, liquidity and taxes are ignored: a forecast is not a trading signal.",
    "Educational prototype, not investment advice.",
]
EXPLANATION_NOTES = [
    "Explanations describe the model, not the market: a large effect is not a cause.",
    "Features in the same family carry overlapping information, so how the credit is split "
    "between them is partly arbitrary; the family totals are more reliable.",
]


@dataclass(frozen=True)
class MarketData:
    prices: pd.DataFrame  # date x symbol
    volumes: pd.DataFrame
    market: pd.Series
    instruments: dict[str, Instrument]  # symbol -> instrument
    excluded: dict[str, str]  # symbol -> reason
    source: str
    synthetic: bool

    @property
    def last_date(self) -> date:
        last: date = pd.Timestamp(self.market.index.max()).date()
        return last


def _finite(value: float) -> float | None:
    return None if value is None or not math.isfinite(value) else float(value)


class MLService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        tracker: Tracker | None = None,
        user_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self._tracker = tracker
        self.user_id = user_id
        self.now = now  # fixed clock for tests; None = the real time

    def cutoff(self) -> date:
        """The last trading day whose end-of-day bar is final.

        Before ~18:00 IST today's bar (if a sync stored one) is a mid-session price, not a close:
        features built on it would describe a day that has not finished.
        """
        return expected_latest_trading_day(
            self.now or datetime.now(UTC), self.settings.market_data_available_after_ist
        )

    @property
    def tracker(self) -> Tracker:
        if self._tracker is None:
            self._tracker = Tracker(self.settings.mlflow_tracking_uri)
        return self._tracker

    # ------------------------------------------------------------------ data
    def market_data(self) -> MarketData:
        source = self.settings.ml_price_source
        benchmark = market_repo.get_benchmark_instrument(self.session, BENCHMARK)
        if benchmark is None:
            raise InsufficientDataError(
                "NIFTY 50 is not in the instrument list (run seed-reference)",
                code="NO_BENCHMARK",
            )
        included, duplicates = repo.equity_universe(self.session, source)
        excluded = {d.symbol: "Same company as its NSE listing; counted once" for d in duplicates}
        ids = [i.id for i in included] + [benchmark.id]
        prices, volumes = repo.price_panels(self.session, ids, source)
        if prices.empty or benchmark.id not in prices.columns:
            raise InsufficientDataError(
                f"No {source} prices for NIFTY 50: sync ^NSEI first", code="NO_DATA"
            )
        final = pd.Timestamp(self.cutoff())
        prices, volumes = prices.loc[:final], volumes.loc[:final]
        market = prices.pop(benchmark.id).dropna()
        volumes = volumes.drop(columns=[benchmark.id], errors="ignore")
        by_id = {i.id: i for i in included}
        prices = prices.rename(columns=lambda i: by_id[i].symbol)
        volumes = volumes.rename(columns=lambda i: by_id[i].symbol)
        return MarketData(
            prices=prices,
            volumes=volumes,
            market=market,
            instruments={i.symbol: i for i in included},
            excluded=excluded,
            source=source,
            synthetic=repo.any_synthetic(self.session, ids, source),
        )

    def _dataset(self, data: MarketData) -> pd.DataFrame:
        dataset = build_dataset(data.prices, data.volumes, data.market)
        stocks = dataset.index.get_level_values("symbol").nunique()
        if stocks < MIN_STOCKS:
            raise InsufficientDataError(
                f"Only {stocks} stocks have a full year of {data.source} prices; at least "
                f"{MIN_STOCKS} are needed (sync the market data first)",
                code="INSUFFICIENT_HISTORY",
                details={"stocks": stocks},
            )
        return dataset

    # ------------------------------------------------------------------ training
    def train(self, task_keys: list[str]) -> list[TrainingOutcome]:
        specs = [self._spec(k) for k in task_keys]
        self.tracker.check()
        data = self.market_data()
        dataset = self._dataset(data)
        outcomes = []
        for spec in specs:
            repo.lock_training(self.session)
            outcome = self._train_task(spec, data, dataset)
            self.session.commit()
            outcomes.append(outcome)
        return outcomes

    def _spec(self, key: str) -> m.TaskSpec:
        if key not in m.TASKS:
            raise NotFoundError(f"Unknown ML task '{key}'", code="UNKNOWN_TASK")
        return m.TASKS[key]

    def _train_task(
        self, spec: m.TaskSpec, data: MarketData, dataset: pd.DataFrame
    ) -> TrainingOutcome:
        seed = self.settings.ml_random_seed
        rows = training.labelled(dataset, spec)
        folds = walk_forward_folds(
            rows.index.get_level_values("date").unique(),
            horizon=spec.horizon,
            min_train_days=self.settings.ml_min_train_days,
            test_days=self.settings.ml_test_days,
        )
        evaluation = training.evaluate(dataset, spec, folds, seed)
        best = evaluation.best_model
        final = training.fit_final(dataset, spec, best.candidate, seed)
        deploy = evaluation.beats_baseline

        symbols = sorted(dataset.index.get_level_values("symbol").unique())
        data_info = {
            "source": data.source,
            "synthetic": data.synthetic,
            "stocks": len(symbols),
            "excluded": data.excluded,
            "first_feature_date": str(dataset.index.get_level_values("date").min().date()),
            "last_price_date": str(data.last_date),
            "labelled_rows": len(rows),
        }
        validation = {
            "method": "walk-forward, expanding window",
            "min_train_days": self.settings.ml_min_train_days,
            "test_days": self.settings.ml_test_days,
            "purge_days": spec.horizon,
            "folds": len(folds),
            "test_rows": evaluation.test_rows,
        }
        comparison = {
            r.candidate.name: {
                "label": r.candidate.label,
                "baseline": r.candidate.is_baseline,
                "mean": {k: _finite(v) for k, v in r.mean.items()},
                "folds": [{k: _finite(v) for k, v in f.metrics.items()} for f in r.folds],
                "folds_beating_baseline": None
                if r.candidate.is_baseline
                else evaluation.folds_won(r.candidate.name),
                "passes_deploy_rule": None
                if r.candidate.is_baseline
                else evaluation.passes(r.candidate.name),
            }
            for r in evaluation.results
        }
        metrics = {
            "primary_metric": spec.primary_metric,
            "chosen": best.candidate.name,
            "best_baseline": evaluation.best_baseline.candidate.name,
            "beats_baseline": deploy,
            "deploy_rule": DEPLOY_RULE,
            "improvement": _finite(evaluation.best_baseline.primary - best.primary),
            "candidates": comparison,
            "folds": [
                {
                    "fold": f.number,
                    "train_start": str(f.train_start),
                    "train_end": str(f.train_end),
                    "test_start": str(f.test_start),
                    "test_end": str(f.test_end),
                    "train_days": f.train_days,
                    "test_days": f.test_days,
                }
                for f in folds
            ],
            "validation": validation,
            "data": data_info,
            # What the chosen model relies on. Stored for a model that failed the deploy rule
            # too: seeing what a failed model leaned on is useful, its forecasts are not.
            "explanation": {
                "shap": xai.global_shap(_learned(final.predictor), xai.recent_rows(dataset)),
                "permutation": xai.permutation_importance(
                    dataset, evaluation, best.candidate.name, seed
                ),
            },
        }
        params = {
            "task": spec.key,
            "horizon_days": spec.horizon,
            "target": spec.target,
            "seed": seed,
            "features": len(FEATURES),
            "source": data.source,
            "stocks": len(symbols),
            "folds": len(folds),
            "min_train_days": self.settings.ml_min_train_days,
            "test_days": self.settings.ml_test_days,
            "purge_days": spec.horizon,
            "chosen": best.candidate.name,
        }
        logged = self.tracker.log_training(spec, evaluation, final, params, metrics)

        previous = repo.deployed(self.session, spec.model_name)
        model = MLModel(
            name=spec.model_name,
            version=repo.next_version(self.session, spec.model_name),
            task=spec.task,
            algorithm=best.candidate.name,
            mlflow_run_id=logged.run_id,
            model_uri=logged.model_uri,
            features=list(FEATURES),
            hyperparameters={**best.candidate.hyperparameters, "seed": seed},
            metrics=metrics,
            train_start=final.train_start,
            train_end=final.train_end,
            test_end=folds[-1].test_end,
            status=MLModelStatus.DEPLOYED if deploy else MLModelStatus.TRAINED,
            description=spec.description,
            deployed_at=datetime.now(UTC) if deploy else None,
        )
        self.session.add(model)
        if previous is not None:
            # Deployed: the new model replaces it. Not deployed: the latest evidence says no
            # learned model beats the baseline any more, so the old one is withdrawn too.
            previous.status = MLModelStatus.RETIRED
        self.session.flush()
        if deploy:
            self.tracker.set_champion(spec, logged.registered_version)
            self._store_predictions(spec, model, final.predictor, dataset, data)
        else:
            self.tracker.clear_champion(spec)
        self.session.add(
            AuditLog(
                user_id=self.user_id,
                action="ml.train",
                entity_type="ml_model",
                entity_id=str(model.id),
                details={
                    "name": spec.model_name,
                    "version": model.version,
                    "status": model.status.value,
                    "chosen": best.candidate.name,
                    "beats_baseline": deploy,
                    "retired": str(previous.id) if previous is not None else None,
                },
                request_id=request_id_ctx.get(),
            )
        )
        logger.info(
            "trained %s v%s (%s): %s %.4f vs baseline %.4f -> %s",
            spec.model_name,
            model.version,
            best.candidate.name,
            spec.primary_metric,
            best.primary,
            evaluation.best_baseline.primary,
            model.status.value,
        )
        return TrainingOutcome(
            task=spec.key,
            model_id=model.id,
            name=model.name,
            version=model.version,
            algorithm=model.algorithm,
            status=model.status.value,
            beats_baseline=deploy,
            primary_metric=spec.primary_metric,
            model_score=best.primary,
            baseline_score=evaluation.best_baseline.primary,
        )

    def _store_predictions(
        self,
        spec: m.TaskSpec,
        model: MLModel,
        predictor: m.Predictor,
        dataset: pd.DataFrame,
        data: MarketData,
    ) -> int:
        """Forecast every stock that has complete features on the last final trading day.

        Stocks without one are not dropped silently: they and the reason are recorded on the
        model (`metrics.latest_forecast.missing`) and shown next to the forecasts.
        """
        as_of = data.last_date
        days = dataset.index.get_level_values("date")
        latest = dataset[days == pd.Timestamp(as_of)]
        have = {str(s) for s in latest.index.get_level_values("symbol")}
        model.metrics = {
            **model.metrics,
            "latest_forecast": {
                "as_of": str(as_of),
                "forecasts": len(latest),
                "missing": _missing_reasons(data, as_of, have),
            },
        }
        if latest.empty:
            return 0
        values = training.to_prediction(spec, predictor.predict(latest[list(FEATURES)]))
        explanations = xai.local_explanations(_learned(predictor), latest, xai.recent_rows(dataset))
        rows = []
        for (_, symbol), value, (_, feats), explanation in zip(
            latest.index, values, latest.iterrows(), explanations, strict=True
        ):
            details: dict[str, Any] = {"synthetic": data.synthetic, "source": data.source}
            if spec.kind is m.TaskKind.REGRESSION:
                details["current_vol_21d"] = float(feats["vol_21d"])
                details["ewma_vol"] = float(feats["ewma_vol"])
            else:
                details["rel_ret_21d"] = float(feats["rel_ret_21d"])
            rows.append(
                MLPrediction(
                    model_id=model.id,
                    instrument_id=data.instruments[str(symbol)].id,
                    as_of_date=as_of,
                    horizon_days=spec.horizon,
                    prediction=float(value),
                    details=details,
                    explanation=explanation,
                )
            )
        repo.replace_predictions(self.session, model.id, as_of, rows)
        return len(rows)

    def predict_all(self) -> dict[str, Any]:
        """Nightly: forecast from the newest prices with each task's DEPLOYED model."""
        done: dict[str, Any] = {}
        data: MarketData | None = None
        dataset: pd.DataFrame | None = None
        for spec in m.TASKS.values():
            model = repo.deployed(self.session, spec.model_name)
            if model is None or not model.model_uri:
                done[spec.key] = "no deployed model"
                continue
            if model.features != list(FEATURES):
                done[spec.key] = "feature list changed since training: retrain"
                continue
            if data is None:
                data = self.market_data()
                dataset = self._dataset(data)
            assert dataset is not None
            predictor = self.tracker.load(spec, model.algorithm, model.model_uri)
            done[spec.key] = self._store_predictions(spec, model, predictor, dataset, data)
            self.session.commit()
        return done

    # ------------------------------------------------------------------ reads
    def models(self, task: str | None = None, limit: int = 50) -> list[MLModelSummary]:
        name = self._spec(task).model_name if task else None
        return [_summary(row) for row in repo.list_models(self.session, name, limit)]

    def model(self, model_id: uuid.UUID) -> MLModelDetail:
        row = repo.get_model(self.session, model_id)
        if row is None:
            raise NotFoundError("Model not found", code="MODEL_NOT_FOUND")
        return _detail(row)

    def predictions(self, task: str, symbols: list[str] | None = None) -> TaskPredictions:
        spec = self._spec(task)
        deployed = repo.deployed(self.session, spec.model_name)
        latest = repo.latest_model(self.session, spec.model_name)
        last_price = self._last_market_date()
        if deployed is None:
            if latest is None:
                message = "No model has been trained for this task yet."
            else:
                message = (
                    f"No model passed the deploy rule against the naive baseline "
                    f"({latest.metrics.get('best_baseline')}): lower mean loss on unseen data "
                    "AND better in most test quarters. "
                    "So no forecast is shown. This is a "
                    "real result: short-horizon stock returns are very hard to predict."
                )
            return TaskPredictions(
                task=spec.key,
                label=spec.prediction_label,
                horizon_days=spec.horizon,
                model=_summary(latest) if latest else None,
                deployed=False,
                message=message,
                as_of=None,
                last_price_date=last_price,
                stale=False,
                rows=[],
                assumptions=ASSUMPTIONS,
                limitations=LIMITATIONS,
            )
        wanted = {s.upper() for s in symbols} if symbols else None
        rows = []
        as_of: date | None = None
        for pred, inst in repo.latest_predictions(self.session, deployed.id):
            as_of = pred.as_of_date
            if wanted and inst.symbol.upper() not in wanted:
                continue
            rows.append(
                PredictionRow(
                    symbol=inst.symbol,
                    name=inst.name,
                    sector=inst.sector,
                    prediction=pred.prediction,
                    details=pred.details,
                )
            )
        stale = as_of is not None and last_price is not None and as_of < last_price
        forecast = deployed.metrics.get("latest_forecast", {})
        missing = forecast.get("missing", {}) if forecast.get("as_of") == str(as_of) else {}
        if wanted:
            missing = {s: r for s, r in missing.items() if s.upper() in wanted}
        return TaskPredictions(
            task=spec.key,
            label=spec.prediction_label,
            horizon_days=spec.horizon,
            model=_summary(deployed),
            deployed=True,
            message=None
            if not stale
            else (
                f"Forecasts are from {as_of}; prices up to {last_price} exist. They are "
                "refreshed after the nightly sync."
            ),
            as_of=as_of,
            last_price_date=last_price,
            stale=stale,
            rows=rows,
            missing=missing,
            assumptions=ASSUMPTIONS,
            limitations=LIMITATIONS,
        )

    # ------------------------------------------------------------------ explanations
    def global_explanation(self, model_id: uuid.UUID) -> GlobalExplanation:
        row = repo.get_model(self.session, model_id)
        if row is None:
            raise NotFoundError("Model not found", code="MODEL_NOT_FOUND")
        spec = next(s for s in m.TASKS.values() if s.model_name == row.name)
        stored = row.metrics.get("explanation")
        if stored is None:
            return GlobalExplanation(
                model=_summary(row),
                available=False,
                message="This version was trained before explanations were added: retrain it.",
                effect_on=_effect_on(spec),
            )
        shap, permutation = stored["shap"], stored["permutation"]
        total = sum(f["mean_abs_shap"] for f in shap["features"].values())
        features = [
            FeatureImportance(
                name=name,
                description=FEATURE_DESCRIPTIONS.get(name, ""),
                group=xai.FEATURE_GROUPS[name],
                mean_abs_shap=f["mean_abs_shap"],
                typical_effect=xai.effect(f["mean_abs_shap"]),
                share=f["mean_abs_shap"] / total if total else 0.0,
                direction=f["direction"],
                **permutation["features"][name],
            )
            for name, f in shap["features"].items()
        ]
        groups = [
            GroupImportance(
                key=key,
                label=xai.GROUP_LABELS[key],
                mean_abs_shap=g["mean_abs_shap"],
                typical_effect=xai.effect(g["mean_abs_shap"]),
                **permutation["groups"][key],
            )
            for key, g in shap["groups"].items()
        ]
        return GlobalExplanation(
            model=_summary(row),
            available=True,
            message=None
            if row.metrics.get("beats_baseline")
            else (
                "This model failed the deploy rule. This shows what it relied on, not what "
                "predicts the market."
            ),
            effect_on=_effect_on(spec),
            base_value=xai.to_output(spec.kind, shap["base"]),
            rows=shap["rows"],
            start=shap["start"],
            end=shap["end"],
            permutation_metric=permutation["metric"],
            permutation_folds=permutation["folds"],
            groups=sorted(groups, key=lambda g: -g.mean_abs_shap),
            features=sorted(features, key=lambda f: -f.mean_abs_shap),
            notes=EXPLANATION_NOTES,
        )

    def local_explanation(self, task: str, symbol: str) -> LocalExplanation:
        spec = self._spec(task)
        deployed = repo.deployed(self.session, spec.model_name)
        if deployed is None:
            raise NotFoundError(
                "No model is deployed for this task, so there is no forecast to explain",
                code="NO_DEPLOYED_MODEL",
            )
        found = repo.latest_prediction(self.session, deployed.id, symbol)
        if found is None:
            missing = {
                **deployed.metrics.get("data", {}).get("excluded", {}),
                **deployed.metrics.get("latest_forecast", {}).get("missing", {}),
            }
            reason = missing.get(symbol.upper(), "it is not in the model's stock universe")
            raise NotFoundError(f"No forecast for {symbol.upper()}: {reason}", code="NO_FORECAST")
        pred, inst = found
        if pred.explanation is None:
            raise NotFoundError(
                "This forecast was stored before explanations were added; the next forecast "
                "run (nightly, or 'python -m app.cli predict') adds one",
                code="NO_EXPLANATION",
            )
        stored = pred.explanation
        features = [
            FeatureContribution(
                name=name,
                description=FEATURE_DESCRIPTIONS.get(name, ""),
                group=xai.FEATURE_GROUPS[name],
                effect=xai.effect(f["shap"]),
                **f,
            )
            for name, f in stored["features"].items()
        ]
        groups = []
        for key, label in xai.GROUP_LABELS.items():
            total = sum(f.shap for f in features if f.group == key)
            groups.append(
                GroupContribution(key=key, label=label, shap=total, effect=xai.effect(total))
            )
        return LocalExplanation(
            task=spec.key,
            symbol=inst.symbol,
            name=inst.name,
            as_of=pred.as_of_date,
            model=_summary(deployed),
            prediction=pred.prediction,
            effect_on=_effect_on(spec),
            base_value=xai.to_output(spec.kind, stored["base"]),
            base_raw=stored["base"],
            output_raw=stored["output"],
            groups=sorted(groups, key=lambda g: -abs(g.shap)),
            features=sorted(features, key=lambda f: -abs(f.shap)),
            notes=EXPLANATION_NOTES,
        )

    def _last_market_date(self) -> date | None:
        """Newest *final* NIFTY 50 bar (a mid-session bar for today does not count)."""
        benchmark = market_repo.get_benchmark_instrument(self.session, BENCHMARK)
        if benchmark is None:
            return None
        dates = market_repo.latest_trade_dates(
            self.session, [benchmark.id], self.settings.ml_price_source
        )
        latest = dates.get(benchmark.id)
        return None if latest is None else min(latest, self.cutoff())


def _learned(predictor: m.Predictor) -> m.Learned:
    if not isinstance(predictor, m.Learned):
        raise TypeError("only learned models are explained, never baselines")
    return predictor


def _effect_on(spec: m.TaskSpec) -> str:
    if spec.kind is m.TaskKind.REGRESSION:
        return "forecast volatility"
    return "odds of beating NIFTY 50"


def _missing_reasons(data: MarketData, as_of: date, have: set[str]) -> dict[str, str]:
    """Why each stock in the universe has no forecast for `as_of`."""
    year = 252
    calendar = data.market.index[data.market.index <= pd.Timestamp(as_of)]
    reasons: dict[str, str] = {}
    for symbol in sorted(set(data.instruments) - have):
        prices = data.prices[symbol].reindex(calendar) if symbol in data.prices else None
        if prices is None or prices.dropna().empty:
            reasons[symbol] = f"No {data.source} prices stored: sync it under Market data"
            continue
        if pd.isna(prices.iloc[-1]):
            reasons[symbol] = f"No price for {as_of}"
            continue
        window = prices.iloc[-(year + 1) :]
        if prices.notna().sum() <= year:
            reasons[symbol] = "Less than a year of price history"
        elif window.isna().any():
            gap = pd.Timestamp(window[window.isna()].index[-1]).date()
            reasons[symbol] = (
                f"Missing price on {gap}: the rolling features need an unbroken year of "
                "prices (a later sync usually fills the gap)"
            )
        else:
            reasons[symbol] = "Volume data missing in the last 3 months"
    return reasons


def _summary(row: MLModel) -> MLModelSummary:
    metrics = row.metrics or {}
    primary = metrics.get("primary_metric", "")
    candidates = metrics.get("candidates", {})
    chosen = candidates.get(metrics.get("chosen", ""), {}).get("mean", {})
    baseline = candidates.get(metrics.get("best_baseline", ""), {}).get("mean", {})
    data = metrics.get("data", {})
    return MLModelSummary(
        id=row.id,
        name=row.name,
        version=row.version,
        task=row.task.value,
        algorithm=row.algorithm,
        status=row.status.value,
        created_at=row.created_at,
        deployed_at=row.deployed_at,
        train_start=row.train_start,
        train_end=row.train_end,
        test_end=row.test_end,
        primary_metric=primary,
        model_score=chosen.get(primary),
        baseline=metrics.get("best_baseline"),
        baseline_score=baseline.get(primary),
        beats_baseline=bool(metrics.get("beats_baseline")),
        stocks=data.get("stocks"),
        synthetic=bool(data.get("synthetic")),
        mlflow_run_id=row.mlflow_run_id,
        model_uri=row.model_uri,
    )


def _detail(row: MLModel) -> MLModelDetail:
    metrics = row.metrics or {}
    primary = metrics.get("primary_metric", "")
    scores = [
        CandidateScore(
            name=name,
            label=c["label"],
            baseline=c["baseline"],
            chosen=name == metrics.get("chosen"),
            mean=c["mean"],
            fold_scores=[f.get(primary) for f in c["folds"]],
            folds_beating_baseline=c.get("folds_beating_baseline"),
            passes_deploy_rule=c.get("passes_deploy_rule"),
        )
        for name, c in metrics.get("candidates", {}).items()
    ]
    return MLModelDetail(
        **_summary(row).model_dump(),
        description=row.description,
        deploy_rule=metrics.get("deploy_rule"),
        features=[
            {"name": f, "description": FEATURE_DESCRIPTIONS.get(f, "")} for f in row.features
        ],
        hyperparameters=row.hyperparameters,
        candidates=scores,
        folds=[FoldOut(**f) for f in metrics.get("folds", [])],
        validation=metrics.get("validation", {}),
        data=metrics.get("data", {}),
        assumptions=ASSUMPTIONS,
        limitations=LIMITATIONS,
    )
