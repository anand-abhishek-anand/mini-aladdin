"""MLflow: experiment tracking and the model registry.

* **Tracking** records each training run: parameters, per-fold metrics, artifacts (the fold
  table, out-of-sample predictions), so any result can be inspected later in the MLflow UI.
* **Registry** versions the trained models under a name (e.g. `volatility_20d` v3). The
  version that passed validation gets the alias `champion`; the nightly forecast job loads
  `models:/<name>@champion`.

Only this module imports MLflow, so the rest of the code does not depend on it.
"""

from __future__ import annotations

import contextlib
import json
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.errors import ServiceUnavailableError
from app.ml import models as m
from app.ml.features import FEATURES
from app.ml.training import Evaluation, FinalModel

CHAMPION = "champion"


@dataclass(frozen=True)
class LoggedModel:
    run_id: str
    experiment_id: str
    registered_version: int
    model_uri: str  # models:/<name>/<version>


def _flavor(algorithm: str) -> Any:
    import mlflow.sklearn
    import mlflow.xgboost

    return mlflow.xgboost if algorithm == "xgboost" else mlflow.sklearn


class Tracker:
    def __init__(self, tracking_uri: str | None, artifact_root: str | None = None) -> None:
        if not tracking_uri:
            raise ServiceUnavailableError(
                "MLflow is not configured (set MLFLOW_TRACKING_URI and start it with "
                "'docker compose up -d mlflow')",
                code="MLFLOW_UNAVAILABLE",
            )
        import mlflow

        self.uri = tracking_uri
        self.artifact_root = artifact_root  # only for tests (a local folder); servers decide
        mlflow.set_tracking_uri(tracking_uri)
        self.client = mlflow.MlflowClient(tracking_uri=tracking_uri)

    def check(self) -> None:
        """Fail fast, before minutes of training, if the server cannot be reached."""
        try:
            self.client.search_experiments(max_results=1)
        except Exception as exc:  # MLflow raises many types (connection, HTTP, REST)
            raise ServiceUnavailableError(
                f"Could not reach MLflow at {self.uri} (is the mlflow container running?)",
                code="MLFLOW_UNAVAILABLE",
            ) from exc

    def _experiment(self, spec: m.TaskSpec) -> str:
        name = f"mini-aladdin/{spec.model_name}"
        found = self.client.get_experiment_by_name(name)
        if found is not None:
            return str(found.experiment_id)
        location = (
            f"{Path(self.artifact_root).as_uri()}/{spec.model_name}" if self.artifact_root else None
        )
        return str(self.client.create_experiment(name, artifact_location=location))

    def log_training(
        self,
        spec: m.TaskSpec,
        evaluation: Evaluation,
        final: FinalModel,
        params: dict[str, Any],
        summary: dict[str, Any],
    ) -> LoggedModel:
        import mlflow
        from mlflow.models import infer_signature

        experiment_id = self._experiment(spec)
        with mlflow.start_run(
            experiment_id=experiment_id, run_name=f"{spec.model_name} training"
        ) as run:
            mlflow.set_tags({"task": spec.key, "chosen": final.candidate.name})
            mlflow.log_params({k: v for k, v in params.items() if not isinstance(v, (dict, list))})
            for result in evaluation.results:
                with mlflow.start_run(
                    experiment_id=experiment_id, run_name=result.candidate.name, nested=True
                ):
                    mlflow.set_tags(
                        {
                            "baseline": str(result.candidate.is_baseline),
                            "label": result.candidate.label,
                        }
                    )
                    if result.candidate.hyperparameters:
                        mlflow.log_params(result.candidate.hyperparameters)
                    for fold in result.folds:
                        mlflow.log_metrics(
                            {k: v for k, v in fold.metrics.items() if v == v}, step=fold.fold
                        )
                    mlflow.log_metrics({f"mean_{k}": v for k, v in result.mean.items() if v == v})
            mlflow.log_metrics(
                {
                    f"best_model_{spec.primary_metric}": evaluation.best_model.primary,
                    f"best_baseline_{spec.primary_metric}": evaluation.best_baseline.primary,
                    "beats_baseline": float(evaluation.beats_baseline),
                }
            )
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                (folder / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
                (folder / "folds.json").write_text(
                    json.dumps([asdict(f) for f in evaluation.folds], indent=2, default=str)
                )
                (folder / "features.json").write_text(json.dumps(list(FEATURES)))
                evaluation.predictions.to_csv(folder / "out_of_sample_predictions.csv.gz")
                mlflow.log_artifacts(str(folder), artifact_path="evaluation")

            estimator = getattr(final.predictor, "estimator", None)
            if estimator is None:
                raise ValueError("baselines are never registered as models")
            sample = pd.DataFrame([[0.0] * len(FEATURES)], columns=list(FEATURES))
            signature = infer_signature(sample, final.predictor.predict(sample))
            info = _flavor(final.candidate.name).log_model(
                estimator,
                name="model",
                registered_model_name=spec.model_name,
                signature=signature,
            )
            version = int(info.registered_model_version)
            return LoggedModel(
                run_id=run.info.run_id,
                experiment_id=experiment_id,
                registered_version=version,
                model_uri=f"models:/{spec.model_name}/{version}",
            )

    def set_champion(self, spec: m.TaskSpec, version: int) -> None:
        self.client.set_registered_model_alias(spec.model_name, CHAMPION, str(version))

    def clear_champion(self, spec: m.TaskSpec) -> None:
        with contextlib.suppress(Exception):  # no alias set yet: nothing to clear
            self.client.delete_registered_model_alias(spec.model_name, CHAMPION)

    def load(self, spec: m.TaskSpec, algorithm: str, model_uri: str) -> m.Predictor:
        try:
            estimator = _flavor(algorithm).load_model(model_uri)
        except Exception as exc:
            raise ServiceUnavailableError(
                f"Could not load {model_uri} from MLflow", code="MLFLOW_UNAVAILABLE"
            ) from exc
        return m.Learned(estimator, spec.kind)
