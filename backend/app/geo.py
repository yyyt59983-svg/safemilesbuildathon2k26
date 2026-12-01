"""Spatial math: haversine, velocity-scaled trigger radius, corridor queries."""

from __future__ import annotations

import math
from typing import Iterable, TypeVar

from app.config import settings

T = TypeVar("T")
EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    φ1, φ2 = math.radians(lat1), math.radians(lat2)
    Δφ = math.radians(lat2 - lat1)
    Δλ = math.radians(lon2 - lon1)
    a = math.sin(Δφ / 2) ** 2 + math.cos(φ1) * math.cos(φ2) * math.sin(Δλ / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def trigger_radius_m(speed_mps: float) -> float:
    """R_trigger = max(R_min, v_ground × t_reaction) — 10–14s advance warning."""
    return max(settings.r_min_meters, speed_mps * settings.t_reaction_seconds)


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    φ1, φ2 = math.radians(lat1), math.radians(lat2)
    Δλ = math.radians(lon2 - lon1)
    y = math.sin(Δλ) * math.cos(φ2)
    x = math.cos(φ1) * math.sin(φ2) - math.sin(φ1) * math.cos(φ2) * math.cos(Δλ)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def within_radius(
    items: Iterable[T],
    lat: float,
    lon: float,
    radius_m: float,
    get_lat,
    get_lon,
) -> list[tuple[T, float]]:
    out: list[tuple[T, float]] = []
    for item in items:
        d = haversine_m(lat, lon, get_lat(item), get_lon(item))
        if d <= radius_m:
            out.append((item, d))
    out.sort(key=lambda x: x[1])
    return out
