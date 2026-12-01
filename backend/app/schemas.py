from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

HazardCategory = Literal["BLACKSPOT", "GHAT", "LANDSLIDE", "WEATHER", "THEFT"]
ServiceDomain = Literal["PUNCTURE", "CRANE", "MECHANIC", "CLINIC"]
POIType = Literal["DHABA", "REST_STOP", "TRUCK_PARK", "CLINIC"]


class HazardOut(BaseModel):
    id: str
    title: str
    category: HazardCategory
    elevation_delta: float
    latitude: float
    longitude: float
    base_radius_meters: int
    voice_script: str
    distance_m: float | None = None
    trigger_radius_m: float | None = None
    eta_seconds: float | None = None
    approaching: bool = False

    class Config:
        from_attributes = True


class MerchantOut(BaseModel):
    id: str
    business_name: str
    service_domain: ServiceDomain
    phone_verified: str
    latitude: float
    longitude: float
    callout_fee_standard: float
    emergency_surcharge: float
    is_24_7: bool
    rating: float
    distance_m: float | None = None
    total_fee: float | None = None

    class Config:
        from_attributes = True


class POIOut(BaseModel):
    id: str
    name: str
    poi_type: POIType
    latitude: float
    longitude: float
    is_24_7: bool
    notes: str
    distance_m: float | None = None

    class Config:
        from_attributes = True


class NearbyQuery(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    speed_mps: float = Field(0.0, ge=0)
    heading_deg: float = Field(0.0, ge=0, lt=360)
    radius_km: float = Field(40.0, gt=0, le=100)


class SOSRequest(BaseModel):
    vehicle_model: str = Field(..., min_length=1, max_length=100)
    latitude: float
    longitude: float
    diagnostic_code: str = Field("GENERAL", max_length=40)
    service_domain: ServiceDomain | None = None
    merchant_id: str | None = None
    emergency: bool = True


class SOSResponse(BaseModel):
    dispatch_id: str
    status: str
    merchant: MerchantOut | None
    message: str
    created_at: datetime


class WeatherHazard(BaseModel):
    latitude: float
    longitude: float
    precipitation_mm_hr: float
    is_hazard: bool
    voice_script: str


class VigilanceReading(BaseModel):
    ear: float
    weaving_index: float
    gaze_sigma: float
    level: Literal[0, 1, 2, 3]
    message: str


class CorridorCacheOut(BaseModel):
    hazards: list[HazardOut]
    merchants: list[MerchantOut]
    pois: list[POIOut]
    cached_at: datetime
    corridor_km: float


class RoadNodeOut(BaseModel):
    id: str
    name: str
    lat: float
    lon: float
    elevation_m: float
    node_type: str
    region: str


class RoadEdgeOut(BaseModel):
    id: str
    u: str
    v: str
    name: str
    road_class: str
    length_m: float
    speed_limit_kmh: float
    base_time_s: float
    lanes: int
    elevation_gain_m: float
    curvature: float
    toll_cost: float
    hazard_risk: float
    geometry: list[list[float]]


class TurnInstructionOut(BaseModel):
    step_index: int
    edge_id: str
    road_name: str
    road_class: str
    maneuver: str
    instruction: str
    distance_m: float
    duration_s: float
    lat: float
    lon: float
    bearing_deg: float


class RouteQuery(BaseModel):
    src: str | None = None
    dst: str | None = None
    src_lat: float | None = None
    src_lon: float | None = None
    dst_lat: float | None = None
    dst_lon: float | None = None
    algorithm: str = "astar"
    weight_mode: str = "time"
    departure_hour: float = Field(9.0, ge=0.0, lt=24.0)
    rain_mm_hr: float = Field(0.0, ge=0.0)
    use_gnn: bool = False
    avoid_hazards: bool = False
    closed_edges: list[str] = Field(default_factory=list)
    live_incidents: dict[str, float] = Field(default_factory=dict)


class AllPathsQuery(BaseModel):
    src: str | None = None
    dst: str | None = None
    src_lat: float | None = None
    src_lon: float | None = None
    dst_lat: float | None = None
    dst_lon: float | None = None
    method: str = "all"  # all | yens | penalty | plateau
    max_paths: int = Field(15, ge=1, le=30)
    max_stretch: float = Field(1.9, ge=1.0, le=3.5)
    departure_hour: float = Field(9.0, ge=0.0, lt=24.0)
    rain_mm_hr: float = Field(0.0, ge=0.0)
    use_gnn: bool = True
    closed_edges: list[str] = Field(default_factory=list)
    live_incidents: dict[str, float] = Field(default_factory=dict)


class RouteOut(BaseModel):
    algorithm: str
    found: bool
    node_path: list[str]
    edge_ids: list[str]
    cost: float
    distance_m: float
    duration_s: float
    explored_nodes: int
    relaxations: int
    query_time_ms: float
    preprocessing_time_ms: float
    geometry: list[list[float]]
    instructions: list[TurnInstructionOut]
    metadata: dict
    gnn_eta: dict | None = None


class MapMatchRequest(BaseModel):
    points: list[list[float]] = Field(..., min_length=2, description="List of [lat, lon] GPS coordinates")


class RerouteRequest(BaseModel):
    current_lat: float = Field(..., ge=-90, le=90)
    current_lon: float = Field(..., ge=-180, le=180)
    dst: str | None = None
    dst_lat: float | None = None
    dst_lon: float | None = None
    departure_hour: float = Field(9.0, ge=0.0, lt=24.0)
    rain_mm_hr: float = Field(0.0, ge=0.0)
    closed_edges: list[str] = Field(default_factory=list)
    live_incidents: dict[str, float] = Field(default_factory=dict)


class RiskTelemetryRequest(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    speed_kmh: float = Field(..., ge=0, le=220)
    weather: str = Field(default="Clear", pattern="^(Clear|Rain|Heavy Rain|Fog)$")
    visibility_m: float = Field(default=800.0, ge=10, le=10000)
    is_night: int = Field(default=0, ge=0, le=1)
    curvature_deg: float = Field(default=5.0, ge=0, le=180)


class RiskRouteRequest(BaseModel):
    geometry: list[list[float]] = Field(..., min_length=2)
    speed_kmh: float = Field(default=55.0, ge=0, le=220)
    weather: str = Field(default="Clear", pattern="^(Clear|Rain|Heavy Rain|Fog)$")
    visibility_m: float = Field(default=800.0, ge=10, le=10000)
    is_night: int = Field(default=0, ge=0, le=1)
