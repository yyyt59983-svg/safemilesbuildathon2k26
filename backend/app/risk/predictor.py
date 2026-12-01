"""Runtime Road Risk Predictor fusing Random Forest ML probability and spatial proximity."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List

import joblib
import pandas as pd

from app.risk.spatial_matcher import HazardZoneIndex, export_seed_hazards_csv, haversine_meters
from app.risk.train_predictor import train_and_save

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DATA_CSV_PATH = BACKEND_ROOT / "data" / "hazard_zones.csv"
MODEL_PATH = BACKEND_ROOT / "models" / "risk_model.joblib"


class RoadRiskPredictor:
    """Singleton AI predictor fusing Random Forest ML risk probability with spatial zone proximity."""

    def __init__(self) -> None:
        export_seed_hazards_csv(DATA_CSV_PATH)
        self.hazard_index = HazardZoneIndex(DATA_CSV_PATH)
        if not MODEL_PATH.exists():
            self.model = train_and_save(MODEL_PATH)
        else:
            self.model = joblib.load(MODEL_PATH)

    def predict_point(
        self,
        lat: float,
        lon: float,
        speed_kmh: float = 50.0,
        weather: str = "Clear",
        visibility_m: float = 800.0,
        is_night: int = 0,
        curvature_deg: float = 5.0,
    ) -> Dict[str, Any]:
        """Compute risk score, tier, alert message, and matched hazard zone for a GPS point."""
        nearby = self.hazard_index.nearest_hazard(lat, lon, radius_m=1000.0)
        zone_category = nearby["zone_category"] if nearby else "None"

        effective_curvature = curvature_deg
        if nearby and zone_category == "Ghat Section" and curvature_deg < 25.0:
            effective_curvature = 45.0

        features = pd.DataFrame([{
            "zone_category": zone_category,
            "weather": weather,
            "speed_kmh": speed_kmh,
            "visibility_m": visibility_m,
            "is_night": is_night,
            "curvature_deg": effective_curvature,
        }])

        ml_prob = float(self.model.predict_proba(features)[0][1])

        proximity_boost = 0.0
        if nearby:
            dist = nearby["distance_m"]
            eff_rad = max(1000.0, float(nearby.get("effective_radius_m", 1000.0)))
            proximity_boost = max(0.0, (eff_rad - dist) / eff_rad)

        final_score = min(1.0, round(0.75 * ml_prob + 0.25 * proximity_boost, 3))

        # Weather-Hazard Coupling: Landslide Zone during Rain/Heavy Rain enforces >= 0.80 floor
        if zone_category == "Landslide Zone" and weather in ("Rain", "Heavy Rain"):
            final_score = max(final_score, 0.80)

        # Elevated Ghat risk boost during Heavy Rain / Fog
        if zone_category == "Ghat Section" and weather in ("Heavy Rain", "Fog"):
            final_score = min(1.0, max(final_score, 0.72))

        if final_score >= 0.70:
            tier = "HIGH"
            loc = nearby["location_name"] if nearby else "High-Risk Segment"
            zone_lbl = zone_category if zone_category != "None" else "Road Corridor"
            alert = f"Caution: Entering {zone_lbl} ({loc}). Reduce speed immediately."
        elif final_score >= 0.40:
            tier = "MODERATE"
            alert = (
                f"Moderate risk near {nearby['location_name']}. Maintain safe following distance."
                if nearby
                else "Moderate road risk ahead. Maintain safe following distance."
            )
        else:
            tier = "LOW"
            alert = "Normal road conditions."

        return {
            "risk_score": round(final_score, 3),
            "ml_probability": round(ml_prob, 3),
            "proximity_boost": round(proximity_boost, 3),
            "risk_tier": tier,
            "alert_message": alert,
            "matched_zone": nearby,
        }

    def score_route(
        self,
        geometry: List[List[float]],
        speed_kmh: float = 55.0,
        weather: str = "Clear",
        visibility_m: float = 800.0,
        is_night: int = 0,
        step_m: float = 250.0,
    ) -> Dict[str, Any]:
        """Sample waypoints every ~step_m along a [lon, lat] polyline and compute route-level risk."""
        if len(geometry) < 2:
            return {
                "peak_risk_score": 0.0,
                "avg_risk_score": 0.0,
                "overall_tier": "LOW",
                "high_risk_segments": 0,
                "moderate_risk_segments": 0,
                "sampled_waypoints": 0,
                "zones_on_route": [],
            }

        sampled: List[tuple[float, float, float]] = [(geometry[0][1], geometry[0][0], 5.0)]
        accum = 0.0
        for i in range(1, len(geometry)):
            lon1, lat1 = geometry[i - 1][0], geometry[i - 1][1]
            lon2, lat2 = geometry[i][0], geometry[i][1]
            seg_d = haversine_meters(lat1, lon1, lat2, lon2)
            accum += seg_d
            if accum >= step_m or i == len(geometry) - 1:
                curv = 5.0
                if i < len(geometry) - 1:
                    lon3, lat3 = geometry[i + 1][0], geometry[i + 1][1]
                    b1 = math.atan2(lon2 - lon1, lat2 - lat1)
                    b2 = math.atan2(lon3 - lon2, lat3 - lat2)
                    curv = min(90.0, abs(math.degrees(b2 - b1)) % 180.0)
                sampled.append((lat2, lon2, curv))
                accum = 0.0

        # Cap sampling for super-long routes to keep endpoint fast
        if len(sampled) > 60:
            stride = max(1, len(sampled) // 60)
            sampled = sampled[::stride]

        rows = []
        near_list = []
        for lat, lon, curv in sampled:
            nearby = self.hazard_index.nearest_hazard(lat, lon, radius_m=1000.0)
            zone_category = nearby["zone_category"] if nearby else "None"
            eff_curv = 45.0 if (nearby and zone_category == "Ghat Section" and curv < 25.0) else curv
            rows.append({
                "zone_category": zone_category,
                "weather": weather,
                "speed_kmh": speed_kmh,
                "visibility_m": visibility_m,
                "is_night": is_night,
                "curvature_deg": eff_curv,
            })
            near_list.append((zone_category, nearby))

        ml_probs = self.model.predict_proba(pd.DataFrame(rows))[:, 1]

        scores: List[float] = []
        high_cnt = 0
        mod_cnt = 0
        zones_seen: Dict[str, Dict[str, Any]] = {}

        for ml_p, (zone_category, nearby) in zip(ml_probs, near_list):
            proximity_boost = 0.0
            if nearby:
                eff_rad = max(1000.0, float(nearby.get("effective_radius_m", 1000.0)))
                proximity_boost = max(0.0, (eff_rad - nearby["distance_m"]) / eff_rad)
            sc = min(1.0, round(0.75 * float(ml_p) + 0.25 * proximity_boost, 3))
            if zone_category == "Landslide Zone" and weather in ("Rain", "Heavy Rain"):
                sc = max(sc, 0.80)
            if zone_category == "Ghat Section" and weather in ("Heavy Rain", "Fog"):
                sc = min(1.0, max(sc, 0.72))

            tier = "HIGH" if sc >= 0.70 else ("MODERATE" if sc >= 0.40 else "LOW")
            scores.append(sc)
            if tier == "HIGH":
                high_cnt += 1
            elif tier == "MODERATE":
                mod_cnt += 1
            if nearby:
                key = nearby["location_name"]
                if key not in zones_seen or sc > zones_seen[key]["risk_score"]:
                    zones_seen[key] = {**nearby, "risk_score": sc, "risk_tier": tier}

        peak = max(scores) if scores else 0.0
        avg = sum(scores) / len(scores) if scores else 0.0
        if peak >= 0.70 or high_cnt > 0:
            tier = "HIGH"
        elif peak >= 0.40 or mod_cnt > 0:
            tier = "MODERATE"
        else:
            tier = "LOW"

        return {
            "peak_risk_score": round(peak, 3),
            "avg_risk_score": round(avg, 3),
            "overall_tier": tier,
            "high_risk_segments": high_cnt,
            "moderate_risk_segments": mod_cnt,
            "sampled_waypoints": len(sampled),
            "zones_on_route": list(zones_seen.values()),
        }


_predictor: RoadRiskPredictor | None = None


def get_risk_predictor() -> RoadRiskPredictor:
    global _predictor
    if _predictor is None:
        _predictor = RoadRiskPredictor()
    return _predictor
