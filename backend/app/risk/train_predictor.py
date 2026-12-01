"""Random Forest Road Risk Predictor training pipeline."""

from __future__ import annotations

import logging
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

logger = logging.getLogger(__name__)


def generate_training_data(n_samples: int = 4000, seed: int = 42) -> pd.DataFrame:
    """Generate realistic road telemetry + hazard context samples for training."""
    rng = np.random.default_rng(seed)

    zone_categories = rng.choice(
        ["None", "Accident Zone", "Ghat Section", "Landslide Zone"],
        size=n_samples,
        p=[0.45, 0.25, 0.18, 0.12],
    )
    weather = rng.choice(
        ["Clear", "Rain", "Heavy Rain", "Fog"],
        size=n_samples,
        p=[0.55, 0.22, 0.13, 0.10],
    )
    speed_kmh = rng.normal(62, 20, size=n_samples).clip(10, 130)
    visibility_m = np.where(
        weather == "Fog",
        rng.uniform(30, 180, size=n_samples),
        np.where(
            weather == "Heavy Rain",
            rng.uniform(100, 350, size=n_samples),
            rng.uniform(500, 1000, size=n_samples),
        ),
    )
    is_night = rng.integers(0, 2, size=n_samples)
    curvature_deg = np.where(
        zone_categories == "Ghat Section",
        rng.uniform(25, 75, size=n_samples),
        rng.uniform(0, 25, size=n_samples),
    )

    risk_logit = (
        -2.4
        + 0.03 * (speed_kmh - 50)
        + 0.65 * is_night
        + 0.02 * curvature_deg
        + np.where(zone_categories == "Accident Zone", 1.1, 0.0)
        + np.where(zone_categories == "Ghat Section", 1.3, 0.0)
        + np.where(zone_categories == "Landslide Zone", 1.5, 0.0)
        + np.where(weather == "Rain", 0.7, 0.0)
        + np.where(weather == "Heavy Rain", 1.4, 0.0)
        + np.where(weather == "Fog", 1.3, 0.0)
        - 0.0015 * visibility_m
    )
    prob = 1.0 / (1.0 + np.exp(-risk_logit))
    high_risk = (prob > 0.52).astype(int)

    return pd.DataFrame({
        "zone_category": zone_categories,
        "weather": weather,
        "speed_kmh": speed_kmh,
        "visibility_m": visibility_m,
        "is_night": is_night,
        "curvature_deg": curvature_deg,
        "high_risk": high_risk,
    })


def train_and_save(model_out: str | Path = "models/risk_model.joblib") -> Pipeline:
    """Train the Random Forest risk pipeline and persist to disk."""
    out_path = Path(model_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    df = generate_training_data()
    X = df.drop(columns=["high_risk"])
    y = df["high_risk"]

    cat_cols = ["zone_category", "weather"]
    num_cols = ["speed_kmh", "visibility_m", "is_night", "curvature_deg"]

    preprocessor = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore"), cat_cols),
            ("num", StandardScaler(), num_cols),
        ]
    )

    pipeline = Pipeline([
        ("prep", preprocessor),
        (
            "clf",
            RandomForestClassifier(
                n_estimators=150,
                max_depth=10,
                random_state=42,
                n_jobs=1,
            ),
        ),
    ])

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=42
    )
    pipeline.fit(X_train, y_train)

    preds = pipeline.predict(X_test)
    logger.info("Validation Report:\n%s", classification_report(y_test, preds, digits=3))

    joblib.dump(pipeline, out_path)
    logger.info("Model saved to %s", out_path)
    return pipeline


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    base_dir = Path(__file__).resolve().parents[2]
    train_and_save(base_dir / "models" / "risk_model.joblib")
