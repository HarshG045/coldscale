"""
ColdScale — Workload Predictor Module
Uses Facebook Prophet to forecast traffic and pre-scale pods.
"""

import csv
import io
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import pandas as pd

from scaler.config import PREDICTIONS_LOG

logger = logging.getLogger("coldscale.predictor")


class WorkloadPredictor:
    """Predicts future RPS using Facebook Prophet."""

    def __init__(self, retrain_interval_minutes: int = 10):
        self.model = None
        self.last_trained: Optional[datetime] = None
        self.retrain_interval_minutes = retrain_interval_minutes
        # Rolling buffers for analytics
        self._recent_errors: List[float] = []  # last 200 error percentages
        self._recent_actuals: List[float] = []  # last 200 actual RPS values
        self._recent_predictions: List[float] = []  # last 200 predicted values

    def train(self, timeseries: List[Dict]) -> bool:
        """Train Prophet on RPS timeseries data (min 20 points)."""
        if len(timeseries) < 20:
            logger.warning("Not enough data (%d points, need 20)", len(timeseries))
            return False
        try:
            logging.getLogger("prophet").setLevel(logging.WARNING)
            logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
            from prophet import Prophet

            df = pd.DataFrame(timeseries)
            df = df.rename(columns={"timestamp": "ds", "value": "y"})
            df["ds"] = pd.to_datetime(df["ds"], utc=True).dt.tz_localize(None)
            df["y"] = df["y"].clip(lower=0.01)

            model = Prophet(
                changepoint_prior_scale=0.05,
                seasonality_prior_scale=10.0,
                interval_width=0.95,
                daily_seasonality=False,
                weekly_seasonality=False,
                yearly_seasonality=False,
            )
            model.add_seasonality(name="minutely", period=1/24, fourier_order=5)

            old_stdout = sys.stdout
            sys.stdout = io.StringIO()
            try:
                model.fit(df)
            finally:
                sys.stdout = old_stdout

            self.model = model
            self.last_trained = datetime.now(timezone.utc)
            logger.info("Prophet trained on %d points", len(df))
            return True
        except Exception as exc:
            logger.error("Prophet training failed: %s", exc)
            return False

    def predict(self, seconds_ahead: int) -> float:
        """Predict RPS at now + seconds_ahead. Returns 0.0 if untrained."""
        if self.model is None:
            return 0.0
        try:
            future_time = datetime.now(timezone.utc) + timedelta(seconds=seconds_ahead)
            future_df = pd.DataFrame({"ds": [future_time.replace(tzinfo=None)]})
            forecast = self.model.predict(future_df)
            yhat = max(float(forecast["yhat"].iloc[0]), 0.0)
            return round(yhat, 2)
        except Exception as exc:
            logger.error("Prediction failed: %s", exc)
            return 0.0

    def get_confidence_interval(self, seconds_ahead: int) -> Tuple[float, float]:
        """Return (yhat_lower, yhat_upper) for the prediction."""
        if self.model is None:
            return (0.0, 0.0)
        try:
            future_time = datetime.now(timezone.utc) + timedelta(seconds=seconds_ahead)
            future_df = pd.DataFrame({"ds": [future_time.replace(tzinfo=None)]})
            forecast = self.model.predict(future_df)
            lower = max(float(forecast["yhat_lower"].iloc[0]), 0.0)
            upper = max(float(forecast["yhat_upper"].iloc[0]), 0.0)
            return (round(lower, 2), round(upper, 2))
        except Exception as exc:
            logger.error("Confidence interval failed: %s", exc)
            return (0.0, 0.0)

    def should_retrain(self) -> bool:
        """True if model needs retraining (None or elapsed > interval)."""
        if self.last_trained is None:
            return True
        elapsed = (datetime.now(timezone.utc) - self.last_trained).total_seconds()
        return elapsed > (self.retrain_interval_minutes * 60)

    def log_prediction(self, predicted: float, actual: float) -> None:
        """Append prediction vs actual to the predictions CSV log."""
        try:
            error_pct = abs(predicted - actual) / actual * 100.0 if actual > 0 else 0.0
            # Update rolling buffers
            self._recent_errors.append(error_pct)
            self._recent_actuals.append(actual)
            self._recent_predictions.append(predicted)
            if len(self._recent_errors) > 200:
                self._recent_errors = self._recent_errors[-200:]
                self._recent_actuals = self._recent_actuals[-200:]
                self._recent_predictions = self._recent_predictions[-200:]

            file_exists = os.path.exists(PREDICTIONS_LOG)
            os.makedirs(os.path.dirname(PREDICTIONS_LOG) or ".", exist_ok=True)
            with open(PREDICTIONS_LOG, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if not file_exists:
                    writer.writerow(["timestamp", "predicted", "actual", "error_pct"])
                writer.writerow([
                    datetime.now(timezone.utc).isoformat(),
                    round(predicted, 2),
                    round(actual, 2),
                    round(error_pct, 2),
                ])
        except OSError as exc:
            logger.error("Failed to log prediction: %s", exc)

    # ------------------------------------------------------------------
    # Advanced analytics
    # ------------------------------------------------------------------
    def detect_anomaly(self, current_rps: float) -> bool:
        """
        Detect if current RPS is anomalous (>3σ from recent mean).
        Returns True if anomaly detected.
        """
        if len(self._recent_actuals) < 20:
            return False
        import statistics
        recent = self._recent_actuals[-50:]
        mean = statistics.mean(recent)
        stdev = statistics.stdev(recent) if len(recent) > 1 else 0
        if stdev == 0:
            return False
        z_score = abs(current_rps - mean) / stdev
        is_anomaly = z_score > 3.0
        if is_anomaly:
            logger.warning(
                "ANOMALY detected: rps=%.1f mean=%.1f stdev=%.1f z=%.1f",
                current_rps, mean, stdev, z_score,
            )
        return is_anomaly

    def get_trend(self) -> str:
        """
        Determine traffic trend from recent actuals.
        Returns: 'up', 'down', or 'stable'
        """
        if len(self._recent_actuals) < 10:
            return "stable"
        recent = self._recent_actuals[-20:]
        first_half = sum(recent[:len(recent)//2]) / (len(recent)//2)
        second_half = sum(recent[len(recent)//2:]) / (len(recent) - len(recent)//2)
        if second_half > first_half * 1.15:
            return "up"
        elif second_half < first_half * 0.85:
            return "down"
        return "stable"

    def get_seasonality_info(self) -> Dict:
        """
        Extract seasonality information from the Prophet model.
        Returns dict with detected seasonality components.
        """
        if self.model is None:
            return {"seasonalities": [], "status": "model_not_trained"}
        try:
            seasonalities = []
            for name, params in self.model.seasonalities.items():
                seasonalities.append({
                    "name": name,
                    "period_days": params["period"],
                    "fourier_order": params["fourier_order"],
                })
            return {"seasonalities": seasonalities, "status": "ok"}
        except Exception as exc:
            logger.error("Failed to get seasonality info: %s", exc)
            return {"seasonalities": [], "status": "error"}

    def get_forecast_accuracy_history(self, limit: int = 50) -> List[Dict]:
        """
        Return recent prediction accuracy entries for graphing.
        Each entry: {predicted, actual, error_pct}
        """
        entries = []
        n = min(limit, len(self._recent_errors))
        for i in range(max(0, len(self._recent_errors) - n), len(self._recent_errors)):
            entries.append({
                "predicted": round(self._recent_predictions[i], 2),
                "actual": round(self._recent_actuals[i], 2),
                "error_pct": round(self._recent_errors[i], 2),
            })
        return entries

    def get_mape(self) -> Optional[float]:
        """MAPE from last 100 predictions. None if < 10 records."""
        try:
            if not os.path.exists(PREDICTIONS_LOG):
                return None
            with open(PREDICTIONS_LOG, "r", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            if len(rows) < 10:
                return None
            recent = rows[-100:]
            errors = []
            for row in recent:
                actual = float(row.get("actual", 0))
                predicted = float(row.get("predicted", 0))
                if actual > 0:
                    errors.append(abs(predicted - actual) / actual * 100.0)
            if not errors:
                return None
            return round(sum(errors) / len(errors), 2)
        except (OSError, ValueError, KeyError) as exc:
            logger.error("Failed to calculate MAPE: %s", exc)
            return None
