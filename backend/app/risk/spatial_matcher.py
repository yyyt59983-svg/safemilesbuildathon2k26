"""Spatial proximity lookup against SafeMiles geocoded hazard zones."""

from __future__ import annotations

import csv
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

CAT_TO_MODEL = {
    "BLACKSPOT": "Accident Zone",
    "GHAT": "Ghat Section",
    "LANDSLIDE": "Landslide Zone",
    "THEFT": "Accident Zone",
    "Accident Zone": "Accident Zone",
    "Ghat Section": "Ghat Section",
    "Landslide Zone": "Landslide Zone",
}


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in meters between two GPS coordinates."""
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def export_seed_hazards_csv(csv_path: str | Path) -> int:
    """Export configured SafeMiles HAZARDS from app.seed into hazard_zones.csv."""
    from app.seed import HAZARDS

    path = Path(csv_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "location_name",
        "zone_category",
        "raw_category",
        "severity",
        "base_radius_meters",
        "elevation_delta",
        "lat",
        "lon",
    ]
    with open(path, mode="w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for h in HAZARDS:
            raw_cat = h["category"]
            rad = int(h.get("base_radius_meters", 500))
            sev = "High" if (raw_cat == "GHAT" and rad >= 900) or (raw_cat == "LANDSLIDE" and rad >= 850) or (raw_cat == "BLACKSPOT" and rad >= 500) else "Medium"
            writer.writerow({
                "location_name": h["title"],
                "zone_category": CAT_TO_MODEL.get(raw_cat, "Accident Zone"),
                "raw_category": raw_cat,
                "severity": sev,
                "base_radius_meters": rad,
                "elevation_delta": float(h.get("elevation_delta", 0.0)),
                "lat": float(h["latitude"]),
                "lon": float(h["longitude"]),
            })
    return len(HAZARDS)


class HazardZoneIndex:
    """In-memory spatial index for SafeMiles Accident, Ghat, and Landslide zones."""

    def __init__(self, csv_path: str | Path) -> None:
        self.zones: List[Dict[str, Any]] = []
        self._load_zones(Path(csv_path))

    def _load_zones(self, csv_path: Path) -> None:
        if not csv_path.exists():
            export_seed_hazards_csv(csv_path)
        with open(csv_path, mode="r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get("lat") and row.get("lon"):
                    self.zones.append({
                        "location_name": row.get("location_name", "Unknown Zone"),
                        "zone_category": row.get("zone_category", "Accident Zone"),
                        "raw_category": row.get("raw_category", "BLACKSPOT"),
                        "severity": row.get("severity", "Medium"),
                        "base_radius_meters": int(float(row.get("base_radius_meters") or 500)),
                        "elevation_delta": float(row.get("elevation_delta") or 0.0),
                        "lat": float(row["lat"]),
                        "lon": float(row["lon"]),
                    })
        logger.info("Loaded %d geocoded hazard zones from %s.", len(self.zones), csv_path)

    def nearest_hazard(
        self, lat: float, lon: float, radius_m: float = 1000.0
    ) -> Optional[Dict[str, Any]]:
        """Return the closest hazard zone within effective radius_m, or None if clear."""
        closest: Optional[Dict[str, Any]] = None
        min_dist = float("inf")

        for zone in self.zones:
            dist = haversine_meters(lat, lon, zone["lat"], zone["lon"])
            eff_radius = max(radius_m, float(zone.get("base_radius_meters", 500)))
            if dist <= eff_radius and dist < min_dist:
                min_dist = dist
                closest = {**zone, "distance_m": round(dist, 1), "effective_radius_m": eff_radius}

        return closest
