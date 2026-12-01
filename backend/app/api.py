import asyncio
import math
import time
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.geo import bearing_deg, haversine_m, trigger_radius_m, within_radius
from app.models import HazardGeofence, RoadsideMerchant, SOSDispatch, TransitPOI, get_db
from app.risk import get_risk_predictor
from app.routing import get_routing_engine
from app.schemas import (
    AllPathsQuery,
    CorridorCacheOut,
    HazardOut,
    MapMatchRequest,
    MerchantOut,
    NearbyQuery,
    POIOut,
    RerouteRequest,
    RiskRouteRequest,
    RiskTelemetryRequest,
    RoadEdgeOut,
    RoadNodeOut,
    RouteOut,
    RouteQuery,
    SOSRequest,
    SOSResponse,
    TurnInstructionOut,
    VigilanceReading,
    WeatherHazard,
)

router = APIRouter()


def _hazard_out(h: HazardGeofence, distance_m: float | None, speed_mps: float, heading: float, lat: float, lon: float) -> HazardOut:
    r = trigger_radius_m(speed_mps)
    approaching = False
    eta = None
    if distance_m is not None:
        approaching = distance_m <= max(r, h.base_radius_meters)
        if speed_mps > 0.5:
            eta = distance_m / speed_mps
        # Prefer hazards roughly ahead (±90°)
        brg = bearing_deg(lat, lon, h.latitude, h.longitude)
        delta = abs((brg - heading + 180) % 360 - 180)
        if delta > 110:
            approaching = False
    script = h.voice_script
    if distance_m is not None:
        if "{dist}" in script:
            script = script.format(dist=int(distance_m))
        elif not script and h.category == "BLACKSPOT":
            script = f"Caution: High-accident blackspot {int(distance_m)} meters ahead. Regulate speed."
        elif script:
            script = f"{script} ({int(distance_m)} m ahead)"
    return HazardOut(
        id=h.id,
        title=h.title,
        category=h.category,  # type: ignore
        elevation_delta=h.elevation_delta,
        latitude=h.latitude,
        longitude=h.longitude,
        base_radius_meters=h.base_radius_meters,
        voice_script=script,
        distance_m=distance_m,
        trigger_radius_m=r,
        eta_seconds=eta,
        approaching=approaching,
    )


def _merchant_out(m: RoadsideMerchant, distance_m: float | None = None, emergency: bool = False) -> MerchantOut:
    fee = float(m.callout_fee_standard)
    surcharge = float(m.emergency_surcharge) if emergency else 0.0
    return MerchantOut(
        id=m.id,
        business_name=m.business_name,
        service_domain=m.service_domain,  # type: ignore
        phone_verified=m.phone_verified,
        latitude=m.latitude,
        longitude=m.longitude,
        callout_fee_standard=fee,
        emergency_surcharge=float(m.emergency_surcharge),
        is_24_7=m.is_24_7,
        rating=m.rating,
        distance_m=distance_m,
        total_fee=fee + surcharge,
    )


@router.get("/health")
async def health():
    return {"status": "ok", "service": settings.app_name}


@router.post("/hazards/nearby", response_model=list[HazardOut])
async def hazards_nearby(body: NearbyQuery, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(HazardGeofence))).scalars().all()
    radius_m = body.radius_km * 1000
    matched = within_radius(rows, body.latitude, body.longitude, radius_m, lambda x: x.latitude, lambda x: x.longitude)
    return [
        _hazard_out(h, dist, body.speed_mps, body.heading_deg, body.latitude, body.longitude)
        for h, dist in matched
    ]


@router.get("/hazards", response_model=list[HazardOut])
async def list_hazards(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(HazardGeofence))).scalars().all()
    return [_hazard_out(h, None, 0, 0, 0, 0) for h in rows]


@router.post("/merchants/nearby", response_model=list[MerchantOut])
async def merchants_nearby(
    body: NearbyQuery,
    service_domain: str | None = None,
    emergency: bool = False,
    radius_cap_km: float | None = Query(None, description="Optional cap; SOS uses 15 km"),
    db: AsyncSession = Depends(get_db),
):
    q = select(RoadsideMerchant)
    if service_domain:
        q = q.where(RoadsideMerchant.service_domain == service_domain.upper())
    rows = (await db.execute(q)).scalars().all()
    cap = radius_cap_km if radius_cap_km is not None else body.radius_km
    radius_m = min(body.radius_km, cap) * 1000
    matched = within_radius(rows, body.latitude, body.longitude, radius_m, lambda x: x.latitude, lambda x: x.longitude)
    return [_merchant_out(m, dist, emergency) for m, dist in matched]


@router.get("/merchants", response_model=list[MerchantOut])
async def list_merchants(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(RoadsideMerchant))).scalars().all()
    return [_merchant_out(m) for m in rows]


@router.get("/pois", response_model=list[POIOut])
async def list_pois(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(TransitPOI))).scalars().all()
    return [
        POIOut(
            id=p.id,
            name=p.name,
            poi_type=p.poi_type,  # type: ignore
            latitude=p.latitude,
            longitude=p.longitude,
            is_24_7=p.is_24_7,
            notes=p.notes,
            distance_m=None,
        )
        for p in rows
    ]


@router.post("/pois/nearby", response_model=list[POIOut])
async def pois_nearby(body: NearbyQuery, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(TransitPOI))).scalars().all()
    radius_m = body.radius_km * 1000
    matched = within_radius(rows, body.latitude, body.longitude, radius_m, lambda x: x.latitude, lambda x: x.longitude)
    return [
        POIOut(
            id=p.id,
            name=p.name,
            poi_type=p.poi_type,  # type: ignore
            latitude=p.latitude,
            longitude=p.longitude,
            is_24_7=p.is_24_7,
            notes=p.notes,
            distance_m=dist,
        )
        for p, dist in matched
    ]


@router.post("/corridor/cache", response_model=CorridorCacheOut)
async def corridor_cache(body: NearbyQuery, db: AsyncSession = Depends(get_db)):
    """Offline corridor package — all spatial lookups within corridor buffer."""
    body.radius_km = settings.corridor_buffer_km
    hazards = await hazards_nearby(body, db)
    merchants_q = NearbyQuery(
        latitude=body.latitude,
        longitude=body.longitude,
        speed_mps=body.speed_mps,
        heading_deg=body.heading_deg,
        radius_km=settings.corridor_buffer_km,
    )
    rows = (await db.execute(select(RoadsideMerchant))).scalars().all()
    matched_m = within_radius(
        rows, body.latitude, body.longitude, settings.corridor_buffer_km * 1000,
        lambda x: x.latitude, lambda x: x.longitude,
    )
    merchants = [_merchant_out(m, d) for m, d in matched_m]
    pois = await pois_nearby(merchants_q, db)
    return CorridorCacheOut(
        hazards=hazards,
        merchants=merchants,
        pois=pois,
        cached_at=datetime.utcnow(),
        corridor_km=settings.corridor_buffer_km,
    )


@router.post("/sos", response_model=SOSResponse)
async def sos_dispatch(body: SOSRequest, db: AsyncSession = Depends(get_db)):
    merchant: RoadsideMerchant | None = None
    distance_m: float | None = None

    if body.merchant_id:
        merchant = await db.get(RoadsideMerchant, body.merchant_id)
        if not merchant:
            raise HTTPException(404, "Merchant not found")
        distance_m = haversine_m(body.latitude, body.longitude, merchant.latitude, merchant.longitude)
    else:
        q = select(RoadsideMerchant)
        if body.service_domain:
            q = q.where(RoadsideMerchant.service_domain == body.service_domain)
        rows = (await db.execute(q)).scalars().all()
        matched = within_radius(
            rows, body.latitude, body.longitude, settings.sos_radius_km * 1000,
            lambda x: x.latitude, lambda x: x.longitude,
        )
        if not matched:
            raise HTTPException(404, f"No verified vendors within {settings.sos_radius_km} km")
        merchant, distance_m = matched[0]

    dispatch = SOSDispatch(
        vehicle_model=body.vehicle_model,
        latitude=body.latitude,
        longitude=body.longitude,
        diagnostic_code=body.diagnostic_code,
        merchant_id=merchant.id,
        status="DISPATCHED",
    )
    db.add(dispatch)
    await db.commit()
    await db.refresh(dispatch)

    mout = _merchant_out(merchant, distance_m, emergency=body.emergency)
    return SOSResponse(
        dispatch_id=dispatch.id,
        status=dispatch.status,
        merchant=mout,
        message=f"SOS sent to {merchant.business_name}. Transparent fee ₹{mout.total_fee:.0f}.",
        created_at=dispatch.created_at,
    )


@router.get("/weather/hazard", response_model=WeatherHazard)
async def weather_hazard(
    latitude: float = Query(...),
    longitude: float = Query(...),
):
    precip = 0.0
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(
                settings.open_meteo_url,
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "current": "precipitation",
                    "timezone": "Asia/Kolkata",
                },
            )
            if r.status_code == 200:
                precip = float(r.json().get("current", {}).get("precipitation") or 0.0)
    except Exception:
        precip = 0.0

    is_hazard = precip > 15.0
    script = (
        "Intense rainfall corridor detected. Aquaplaning risk high. Maintain distance."
        if is_hazard
        else "Weather clear on corridor."
    )
    return WeatherHazard(
        latitude=latitude,
        longitude=longitude,
        precipitation_mm_hr=precip,
        is_hazard=is_hazard,
        voice_script=script,
    )


@router.post("/vigilance/evaluate", response_model=VigilanceReading)
async def evaluate_vigilance(
    ear: float = Query(..., ge=0, le=1),
    weaving_index: float = Query(..., ge=0),
    gaze_sigma: float = Query(0.0, ge=0),
):
    """
    EAR heuristic: sustained EAR < 0.20 → Level-1.
    W_index = ∫|a_y| dt · (1 + σ_gaze) — elevated weaving escalates.
    """
    level = 0
    message = "Vigilance nominal"

    if ear < 0.20:
        level = 1
        message = "Level-1: Micro-sleep risk — eyes closing. Auditory warning."
    if ear < 0.15 or weaving_index > 8.0:
        level = 2
        message = "Level-2: Critical fatigue / lane weave. Mandatory rest-stop routing."
    if ear < 0.12 and weaving_index > 12.0:
        level = 3
        message = "Level-3: Cabin siren + emergency kin broadcast recommended."

    if level == 0 and weaving_index > 5.0:
        level = 1
        message = "Level-1: Lateral weaving detected. Regulate steering."

    if gaze_sigma > 0.35 and level < 1:
        level = 1
        message = "Level-1: Gaze distraction variance elevated."

    return VigilanceReading(
        ear=ear,
        weaving_index=weaving_index,
        gaze_sigma=gaze_sigma,
        level=level,  # type: ignore
        message=message,
    )


@router.get("/geo/trigger-radius")
async def calc_trigger_radius(speed_mps: float = Query(0, ge=0)):
    r = trigger_radius_m(speed_mps)
    return {
        "speed_mps": speed_mps,
        "speed_kmh": speed_mps * 3.6,
        "trigger_radius_m": r,
        "r_min": settings.r_min_meters,
        "t_reaction": settings.t_reaction_seconds,
    }


def _serialize_route(res, gnn_eta: dict | None = None) -> RouteOut:
    return RouteOut(
        algorithm=res.algorithm,
        found=res.found,
        node_path=res.node_path,
        edge_ids=res.edge_ids,
        cost=res.cost,
        distance_m=res.distance_m,
        duration_s=res.duration_s,
        explored_nodes=res.explored_nodes,
        relaxations=res.relaxations,
        query_time_ms=res.query_time_ms,
        preprocessing_time_ms=res.preprocessing_time_ms,
        geometry=res.geometry,
        instructions=[
            TurnInstructionOut(
                step_index=ins.step_index,
                edge_id=ins.edge_id,
                road_name=ins.road_name,
                road_class=ins.road_class,
                maneuver=ins.maneuver,
                instruction=ins.instruction,
                distance_m=ins.distance_m,
                duration_s=ins.duration_s,
                lat=ins.lat,
                lon=ins.lon,
                bearing_deg=ins.bearing_deg,
            )
            for ins in res.instructions
        ],
        metadata=res.metadata,
        gnn_eta=gnn_eta,
    )


@router.get("/routing/network")
async def routing_network():
    engine = get_routing_engine()
    g = engine.graph
    return {
        "nodes": [
            RoadNodeOut(
                id=n.id,
                name=n.name,
                lat=n.lat,
                lon=n.lon,
                elevation_m=n.elevation_m,
                node_type=n.node_type,
                region=n.region,
            )
            for n in g.nodes.values()
        ],
        "edges": [
            RoadEdgeOut(
                id=e.id,
                u=e.u,
                v=e.v,
                name=e.name,
                road_class=e.road_class,
                length_m=round(e.length_m, 1),
                speed_limit_kmh=e.speed_limit_kmh,
                base_time_s=round(e.base_time_s, 1),
                lanes=e.lanes,
                elevation_gain_m=round(e.elevation_gain_m, 1),
                curvature=e.curvature,
                toll_cost=e.toll_cost,
                hazard_risk=e.hazard_risk,
                geometry=e.geometry,
            )
            for e in g.edges.values()
        ],
        "algorithms": [
            {"id": "dijkstra", "name": "Dijkstra", "group": "Core Search"},
            {"id": "astar", "name": "A* Search", "group": "Core Search"},
            {"id": "bidirectional_dijkstra", "name": "Bidirectional Dijkstra", "group": "Core Search"},
            {"id": "bidirectional_astar", "name": "Bidirectional A*", "group": "Core Search"},
            {"id": "bellman_ford", "name": "Bellman-Ford", "group": "Core / Negative Weights"},
            {"id": "floyd_warshall", "name": "Floyd-Warshall APSP", "group": "Classical APSP"},
            {"id": "johnsons", "name": "Johnson's APSP", "group": "Classical APSP"},
            {"id": "contraction_hierarchies", "name": "Contraction Hierarchies (CH)", "group": "Speed-Up Preprocessing"},
            {"id": "cch", "name": "Customizable CH (CCH)", "group": "Customizable Preprocessing"},
            {"id": "crp", "name": "Customizable Route Planning (CRP)", "group": "Customizable Preprocessing"},
            {"id": "alt", "name": "ALT (Landmarks + Triangle Ineq)", "group": "Speed-Up Preprocessing"},
            {"id": "hub_labeling", "name": "Hub Labeling (2-Hop PLL)", "group": "Speed-Up Preprocessing"},
            {"id": "transit_node_routing", "name": "Transit Node Routing (TNR)", "group": "Speed-Up Preprocessing"},
            {"id": "tdsp", "name": "Time-Dependent Shortest Path", "group": "Traffic & Dynamic"},
            {"id": "gnn_weighted", "name": "ST-GNN Traffic-Weighted A*", "group": "ML / GNN ETA"},
            {"id": "yens_k_shortest", "name": "Yen's k-Shortest Loopless", "group": "Multi-Path"},
            {"id": "penalty", "name": "Penalty Edge-Weight Perturbation", "group": "Multi-Path"},
            {"id": "plateau", "name": "Plateau / Via-Node Routing", "group": "Multi-Path"},
        ],
    }


def _trim_backtrack_loop(
    geom: list[list[float]],
    src_lat: float,
    src_lon: float,
    dst_lat: float,
    dst_lon: float,
) -> tuple[list[list[float]], int]:
    """Remove U-turn/median backtrack loops near origin so navigation starts strictly forward from live GPS."""
    if len(geom) < 3:
        return geom, 0

    best_idx = 0
    max_d = 0.0
    best_d = haversine_m(src_lat, src_lon, geom[0][1], geom[0][0])
    limit = min(len(geom) - 1, 90)
    cum = 0.0

    for i in range(limit):
        if i > 0:
            cum += haversine_m(geom[i - 1][1], geom[i - 1][0], geom[i][1], geom[i][0])
        if cum > 4000.0:
            break
        d_i = haversine_m(src_lat, src_lon, geom[i][1], geom[i][0])
        if d_i > max_d:
            max_d = d_i
        # If the route wandered out >120m and then looped back close to src (median U-turn), jump to the return pass
        if max_d > 120.0 and d_i <= max(240.0, best_d * 1.35) and i > 2:
            if d_i < best_d or max_d > 220.0:
                best_d = d_i
                best_idx = i
        elif i <= 6 and d_i < best_d:
            best_d = d_i
            best_idx = i

    trimmed = [[round(src_lon, 6), round(src_lat, 6)]] + [list(pt) for pt in geom[best_idx:]]
    # Ensure ending cleanly at exact destination coordinate
    if haversine_m(dst_lat, dst_lon, trimmed[-1][1], trimmed[-1][0]) > 15.0:
        trimmed.append([round(dst_lon, 6), round(dst_lat, 6)])
    return trimmed, best_idx


def _stitch_corridor_route_hmm(
    engine,
    route_dict: dict,
    src_lat: float | None,
    src_lon: float | None,
    dst_lat: float | None,
    dst_lon: float | None,
) -> dict:
    """Anchor SafeMiles corridor-algorithm route geometry precisely to live GPS origin & destination via HMM snap."""
    geom = [list(pt) for pt in (route_dict.get("geometry") or [])]
    node_path = route_dict.get("node_path") or []
    if len(geom) < 2:
        return route_dict

    if src_lat is not None and src_lon is not None:
        # 1. Check if live GPS already lies along the forward route geometry
        best_i = 0
        best_d = float("inf")
        scan_lim = min(len(geom), max(12, len(geom) // 2))
        for i in range(scan_lim):
            d = haversine_m(src_lat, src_lon, geom[i][1], geom[i][0])
            if d < best_d:
                best_d = d
                best_i = i

        if best_d <= 450.0:
            geom = geom[best_i:]
        elif node_path:
            # 2. Slice forward along the snapped highway edge toward node_path[0]
            snap_src = engine.hmm_matcher.snap_point(src_lat, src_lon)
            edge = engine.graph.edges[snap_src.edge_id]
            n0 = node_path[0]
            if n0 in (edge.u, edge.v) and len(edge.geometry) >= 2:
                eg = edge.geometry
                k_best = min(
                    range(len(eg)),
                    key=lambda idx: haversine_m(src_lat, src_lon, eg[idx][1], eg[idx][0]),
                )
                prefix = list(reversed(eg[: k_best + 1])) if n0 == edge.u else list(eg[k_best:])
                if len(prefix) >= 2:
                    geom = prefix[:-1] + geom

        if haversine_m(src_lat, src_lon, geom[0][1], geom[0][0]) > 12.0:
            geom.insert(0, [round(src_lon, 6), round(src_lat, 6)])

    if dst_lat is not None and dst_lon is not None and len(geom) >= 2:
        best_j = len(geom) - 1
        best_dj = float("inf")
        start_scan = max(0, len(geom) - max(12, len(geom) // 2))
        for j in range(start_scan, len(geom)):
            d = haversine_m(dst_lat, dst_lon, geom[j][1], geom[j][0])
            if d < best_dj:
                best_dj = d
                best_j = j

        if best_dj <= 450.0 and best_j >= 1:
            geom = geom[: best_j + 1]
        elif node_path:
            snap_dst = engine.hmm_matcher.snap_point(dst_lat, dst_lon)
            d_edge = engine.graph.edges[snap_dst.edge_id]
            n_last = node_path[-1]
            if n_last in (d_edge.u, d_edge.v) and len(d_edge.geometry) >= 2:
                deg = d_edge.geometry
                k_dst = min(
                    range(len(deg)),
                    key=lambda idx: haversine_m(dst_lat, dst_lon, deg[idx][1], deg[idx][0]),
                )
                suffix = list(deg[: k_dst + 1]) if n_last == d_edge.u else list(reversed(deg[k_dst:]))
                if len(suffix) >= 2:
                    geom = geom + suffix[1:]

        if haversine_m(dst_lat, dst_lon, geom[-1][1], geom[-1][0]) > 12.0:
            geom.append([round(dst_lon, 6), round(dst_lat, 6)])

    route_dict["geometry"] = geom
    if route_dict.get("instructions") and src_lat is not None and src_lon is not None:
        route_dict["instructions"][0]["lat"] = src_lat
        route_dict["instructions"][0]["lon"] = src_lon
    return route_dict


async def _osrm_road_routes(
    src_lat: float,
    src_lon: float,
    dst_lat: float,
    dst_lon: float,
    alternatives: bool = True,
) -> list[dict]:
    """Fetch real street-level OSRM driving route(s), probing across divided medians to avoid U-turn backtracks."""
    target_brg = math.radians(bearing_deg(src_lat, src_lon, dst_lat, dst_lon))
    cos_lat = max(0.1, math.cos(math.radians(src_lat)))
    probes = [(src_lat, src_lon)]
    for sign in (1, -1):
        perp = target_brg + sign * (math.pi / 2.0)
        plat = src_lat + (55.0 * math.cos(perp)) / 111132.0
        plon = src_lon + (55.0 * math.sin(perp)) / (111320.0 * cos_lat)
        probes.append((plat, plon))

    async def _fetch_probe(client: httpx.AsyncClient, p_lat: float, p_lon: float) -> list[dict]:
        url = f"https://router.project-osrm.org/route/v1/driving/{p_lon},{p_lat};{dst_lon},{dst_lat}"
        params = {
            "overview": "full",
            "geometries": "geojson",
            "steps": "true",
            "alternatives": "true" if alternatives else "false",
        }
        try:
            r = await client.get(url, params=params, headers={"User-Agent": "SafeMiles/2.4"})
            if r.status_code == 200:
                return r.json().get("routes") or []
        except Exception:
            pass
        return []

    routes_out: list[dict] = []
    try:
        async with httpx.AsyncClient(timeout=4.5) as client:
            probe_results = await asyncio.gather(*[_fetch_probe(client, la, lo) for la, lo in probes])

        # Choose the probe whose fastest route has minimum distance (eliminates divided-highway U-turn detours)
        best_probe_routes = min(
            (res for res in probe_results if res),
            key=lambda res: float(res[0].get("distance") or 1e12),
            default=[],
        )

        for idx, rt in enumerate(best_probe_routes):
            raw_geom = rt.get("geometry", {}).get("coordinates") or []
            if len(raw_geom) < 2:
                continue
            geom, trim_idx = _trim_backtrack_loop(raw_geom, src_lat, src_lon, dst_lat, dst_lon)
            dist_m = float(rt.get("distance") or haversine_m(src_lat, src_lon, dst_lat, dst_lon))
            dur_s = float(rt.get("duration") or max(60.0, dist_m / 12.0))
            instructions: list[dict] = []
            step_idx = 1
            for leg in rt.get("legs") or []:
                for st in leg.get("steps") or []:
                    man = st.get("maneuver") or {}
                    mtype = str(man.get("type") or "continue").upper()
                    mod = str(man.get("modifier") or "").upper()
                    # Skip immediate U-turn / backtrack instructions removed by median probe/trim
                    if trim_idx > 3 and step_idx <= 2 and mtype in ("TURN", "END OF ROAD") and haversine_m(src_lat, src_lon, float((man.get("location") or [src_lon, src_lat])[1]), float((man.get("location") or [src_lon, src_lat])[0])) > 120.0:
                        continue
                    maneuver = f"{mtype}_{mod}".strip("_") if mod else mtype
                    if mtype == "ARRIVE":
                        maneuver = "ARRIVE"
                    road_name = st.get("name") or st.get("ref") or "Local Road"
                    loc = man.get("location") or [src_lon, src_lat]
                    st_dist = float(st.get("distance") or 0.0)
                    st_dur = float(st.get("duration") or 0.0)
                    if step_idx == 1 or mtype == "DEPART":
                        instr = f"Start on {road_name}"
                        loc = [src_lon, src_lat]
                    elif mtype == "ARRIVE":
                        instr = f"Arrive at destination on {road_name}"
                    elif mod:
                        instr = f"{mtype.title()} {mod.lower()} onto {road_name}"
                    else:
                        instr = f"Continue onto {road_name}"
                    instructions.append({
                        "step_index": step_idx,
                        "edge_id": f"osrm_{idx}_{step_idx}",
                        "road_name": road_name,
                        "road_class": "OSRM Road",
                        "maneuver": maneuver,
                        "instruction": instr,
                        "distance_m": round(st_dist, 1),
                        "duration_s": round(st_dur, 1),
                        "lat": float(loc[1]),
                        "lon": float(loc[0]),
                        "bearing_deg": float(man.get("bearing_after") or bearing_deg(src_lat, src_lon, dst_lat, dst_lon)),
                    })
                    step_idx += 1
            if not instructions:
                instructions = [
                    {
                        "step_index": 1,
                        "edge_id": f"osrm_{idx}_1",
                        "road_name": "On-Road Corridor",
                        "road_class": "Highway",
                        "maneuver": "DEPART",
                        "instruction": f"Head toward destination ({dist_m / 1000:.1f} km)",
                        "distance_m": round(dist_m, 1),
                        "duration_s": round(dur_s, 1),
                        "lat": src_lat,
                        "lon": src_lon,
                        "bearing_deg": round(bearing_deg(src_lat, src_lon, dst_lat, dst_lon), 1),
                    },
                    {
                        "step_index": 2,
                        "edge_id": f"osrm_{idx}_2",
                        "road_name": "Destination",
                        "road_class": "Local Road",
                        "maneuver": "ARRIVE",
                        "instruction": "Arrive at destination",
                        "distance_m": 0.0,
                        "duration_s": 0.0,
                        "lat": dst_lat,
                        "lon": dst_lon,
                        "bearing_deg": 0.0,
                    },
                ]
            routes_out.append({
                "algorithm": "osrm_street",
                "found": True,
                "node_path": [f"custom_{src_lat:.4f},{src_lon:.4f}", f"custom_{dst_lat:.4f},{dst_lon:.4f}"],
                "edge_ids": [f"osrm_route_{idx}"],
                "cost": round(dur_s, 2),
                "distance_m": round(dist_m, 1),
                "duration_s": round(dur_s, 1),
                "explored_nodes": len(geom),
                "relaxations": len(instructions),
                "query_time_ms": 0.0,
                "preprocessing_time_ms": 0.0,
                "geometry": geom,
                "instructions": instructions,
                "metadata": {
                    "label": "Fastest Street Route" if idx == 0 else f"Alternate Route #{idx + 1}",
                    "source": "osrm",
                    "stretch_ratio": round(dur_s / routes_out[0]["duration_s"], 2) if idx > 0 and routes_out else 1.0,
                },
                "gnn_eta": {
                    "gnn_predicted_eta_s": round(dur_s, 1),
                    "eta_low_s": round(dur_s * 0.9, 1),
                    "eta_high_s": round(dur_s * 1.15, 1),
                },
            })
    except Exception:
        pass

    if not routes_out:
        dist_m = haversine_m(src_lat, src_lon, dst_lat, dst_lon)
        dur_s = max(60.0, dist_m / 11.1)
        pts = [
            [round(src_lon + (dst_lon - src_lon) * (i / 6.0), 6), round(src_lat + (dst_lat - src_lat) * (i / 6.0), 6)]
            for i in range(7)
        ]
        brg = round(bearing_deg(src_lat, src_lon, dst_lat, dst_lon), 1)
        routes_out.append({
            "algorithm": "direct_connector",
            "found": True,
            "node_path": [f"custom_{src_lat:.4f},{src_lon:.4f}", f"custom_{dst_lat:.4f},{dst_lon:.4f}"],
            "edge_ids": ["direct_connector_0"],
            "cost": round(dur_s, 2),
            "distance_m": round(dist_m, 1),
            "duration_s": round(dur_s, 1),
            "explored_nodes": 2,
            "relaxations": 2,
            "query_time_ms": 0.0,
            "preprocessing_time_ms": 0.0,
            "geometry": pts,
            "instructions": [
                {
                    "step_index": 1,
                    "edge_id": "direct_connector_0",
                    "road_name": "Direct Corridor",
                    "road_class": "Connector",
                    "maneuver": "DEPART",
                    "instruction": f"Proceed toward destination ({dist_m / 1000:.1f} km)",
                    "distance_m": round(dist_m, 1),
                    "duration_s": round(dur_s, 1),
                    "lat": src_lat,
                    "lon": src_lon,
                    "bearing_deg": brg,
                },
                {
                    "step_index": 2,
                    "edge_id": "direct_connector_1",
                    "road_name": "Destination",
                    "road_class": "Connector",
                    "maneuver": "ARRIVE",
                    "instruction": "Arrive at destination",
                    "distance_m": 0.0,
                    "duration_s": 0.0,
                    "lat": dst_lat,
                    "lon": dst_lon,
                    "bearing_deg": 0.0,
                },
            ],
            "metadata": {"label": "Direct Connector", "source": "fallback", "stretch_ratio": 1.0},
            "gnn_eta": {
                "gnn_predicted_eta_s": round(dur_s, 1),
                "eta_low_s": round(dur_s * 0.9, 1),
                "eta_high_s": round(dur_s * 1.15, 1),
            },
        })
    return routes_out


@router.post("/routing/solve", response_model=RouteOut)
async def routing_solve(body: RouteQuery):
    engine = get_routing_engine()
    try:
        src, snap_src = engine.resolve_endpoint(body.src, body.src_lat, body.src_lon)
        dst, snap_dst = engine.resolve_endpoint(body.dst, body.dst_lat, body.dst_lon)
        has_coords = (
            body.src_lat is not None
            and body.src_lon is not None
            and body.dst_lat is not None
            and body.dst_lon is not None
        )
        if has_coords:
            pts_dist = haversine_m(body.src_lat, body.src_lon, body.dst_lat, body.dst_lon)
            hmm_src_dist = engine.hmm_matcher.snap_point(body.src_lat, body.src_lon).distance_m
            hmm_dst_dist = engine.hmm_matcher.snap_point(body.dst_lat, body.dst_lon).distance_m
            if pts_dist > 30 and (src == dst or hmm_src_dist > 1500 or hmm_dst_dist > 1500):
                street_routes = await _osrm_road_routes(body.src_lat, body.src_lon, body.dst_lat, body.dst_lon, alternatives=False)
                if street_routes:
                    rt = street_routes[0]
                    rt["algorithm"] = body.algorithm
                    return rt
        res = engine.run_single(
            src,
            dst,
            algorithm=body.algorithm,
            weight_mode=body.weight_mode,
            departure_hour=body.departure_hour,
            rain_mm_hr=body.rain_mm_hr,
            use_gnn=body.use_gnn,
            live_incidents=body.live_incidents or None,
            closed_edges=set(body.closed_edges) if body.closed_edges else None,
            avoid_hazards=body.avoid_hazards,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    gnn_eta = engine.gnn.predict_route_eta(res.edge_ids, body.departure_hour, body.rain_mm_hr) if res.found else None
    res.metadata = {**res.metadata, "snapped_src": snap_src, "snapped_dst": snap_dst}
    out_dict = _serialize_route(res, gnn_eta).model_dump()
    return _stitch_corridor_route_hmm(engine, out_dict, body.src_lat, body.src_lon, body.dst_lat, body.dst_lon)


def _weather_label(rain_mm_hr: float) -> tuple[str, float]:
    if rain_mm_hr >= 15.0:
        return "Heavy Rain", 220.0
    if rain_mm_hr >= 1.0:
        return "Rain", 550.0
    return "Clear", 850.0


def _attach_route_ai_risk(paths: list[dict], departure_hour: float, rain_mm_hr: float) -> list[dict]:
    predictor = get_risk_predictor()
    weather_lbl, vis_m = _weather_label(rain_mm_hr)
    is_night = 1 if (departure_hour < 6.0 or departure_hour >= 19.0) else 0
    for p in paths:
        geom = p.get("geometry") or []
        if len(geom) >= 2:
            risk = predictor.score_route(
                geom,
                speed_kmh=60.0,
                weather=weather_lbl,
                visibility_m=vis_m,
                is_night=is_night,
            )
            p.setdefault("metadata", {})
            p["metadata"]["ai_risk"] = risk
    return paths


@router.post("/routing/all-paths")
async def routing_all_paths(body: AllPathsQuery):
    engine = get_routing_engine()
    try:
        src, snap_src = engine.resolve_endpoint(body.src, body.src_lat, body.src_lon)
        dst, snap_dst = engine.resolve_endpoint(body.dst, body.dst_lat, body.dst_lon)
        has_coords = (
            body.src_lat is not None
            and body.src_lon is not None
            and body.dst_lat is not None
            and body.dst_lon is not None
        )
        if has_coords:
            pts_dist = haversine_m(body.src_lat, body.src_lon, body.dst_lat, body.dst_lon)
            hmm_src_dist = engine.hmm_matcher.snap_point(body.src_lat, body.src_lon).distance_m
            hmm_dst_dist = engine.hmm_matcher.snap_point(body.dst_lat, body.dst_lon).distance_m
            if pts_dist > 30 and (src == dst or hmm_src_dist > 1500 or hmm_dst_dist > 1500):
                street_routes = await _osrm_road_routes(body.src_lat, body.src_lon, body.dst_lat, body.dst_lon, alternatives=True)
                _attach_route_ai_risk(street_routes, body.departure_hour, body.rain_mm_hr)
                return {
                    "src": src,
                    "dst": dst,
                    "snapped_src": snap_src,
                    "snapped_dst": snap_dst,
                    "method": "osrm_street",
                    "total_found": len(street_routes),
                    "paths": street_routes,
                }
        items = engine.compute_multi_paths(
            src,
            dst,
            method=body.method,
            max_paths=body.max_paths,
            max_stretch=body.max_stretch,
            departure_hour=body.departure_hour,
            rain_mm_hr=body.rain_mm_hr,
            use_gnn=body.use_gnn,
            live_incidents=body.live_incidents or None,
            closed_edges=set(body.closed_edges) if body.closed_edges else None,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    serialized = [
        _stitch_corridor_route_hmm(
            engine,
            _serialize_route(item["route"], item["gnn_eta"]).model_dump(),
            body.src_lat,
            body.src_lon,
            body.dst_lat,
            body.dst_lon,
        )
        for item in items
    ]
    _attach_route_ai_risk(serialized, body.departure_hour, body.rain_mm_hr)
    return {
        "src": src,
        "dst": dst,
        "snapped_src": snap_src,
        "snapped_dst": snap_dst,
        "method": body.method,
        "total_found": len(serialized),
        "paths": serialized,
    }


@router.post("/routing/benchmark")
async def routing_benchmark(body: RouteQuery):
    engine = get_routing_engine()
    try:
        src, _ = engine.resolve_endpoint(body.src, body.src_lat, body.src_lon)
        dst, _ = engine.resolve_endpoint(body.dst, body.dst_lat, body.dst_lon)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return engine.benchmark_all(src, dst)


@router.post("/routing/map-match")
async def routing_map_match(body: MapMatchRequest):
    engine = get_routing_engine()
    pts = [(float(p[0]), float(p[1])) for p in body.points if len(p) >= 2]
    if len(pts) < 2:
        raise HTTPException(400, "At least 2 [lat, lon] points required")
    return engine.hmm_matcher.match_trace(pts)


@router.post("/routing/reroute")
async def routing_reroute(body: RerouteRequest):
    engine = get_routing_engine()
    try:
        dst, snap_dst = engine.resolve_endpoint(body.dst, body.dst_lat, body.dst_lon)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    out = engine.reroute(
        body.current_lat,
        body.current_lon,
        dst,
        departure_hour=body.departure_hour,
        rain_mm_hr=body.rain_mm_hr,
        live_incidents=body.live_incidents or None,
        closed_edges=set(body.closed_edges) if body.closed_edges else None,
    )
    res = out["route"]
    gnn_eta = engine.gnn.predict_route_eta(res.edge_ids, body.departure_hour, body.rain_mm_hr) if res.found else None
    return {
        "snapped": out["snapped"],
        "snapped_dst": snap_dst,
        "adjusted_duration_s": out["adjusted_duration_s"],
        "adjusted_distance_m": out["adjusted_distance_m"],
        "route": _serialize_route(res, gnn_eta).model_dump(),
    }


@router.get("/routing/gnn-traffic")
async def routing_gnn_traffic(
    hour: float = Query(9.0, ge=0.0, lt=24.0),
    rain_mm_hr: float = Query(0.0, ge=0.0),
):
    engine = get_routing_engine()
    preds = engine.gnn.predict_network(hour, rain_mm_hr)
    return {
        "model": "ST-GNN (2-Layer GCN + Temporal Fourier)",
        "hour": hour,
        "rain_mm_hr": rain_mm_hr,
        "train_rmse": round(engine.gnn.train_rmse, 4),
        "segments": preds,
    }


@router.get("/routing/snap")
async def routing_snap(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
):
    engine = get_routing_engine()
    snap = engine.hmm_matcher.snap_point(lat, lon)
    edge = engine.graph.edges[snap.edge_id]
    nearest_node = edge.u if snap.fraction < 0.5 else edge.v
    return {
        "raw_lat": lat,
        "raw_lon": lon,
        "snapped_lat": round(snap.lat, 6),
        "snapped_lon": round(snap.lon, 6),
        "edge_id": snap.edge_id,
        "road_name": edge.name,
        "road_class": edge.road_class,
        "node_id": nearest_node,
        "node_name": engine.graph.nodes[nearest_node].name,
        "offset_m": round(snap.distance_m, 2),
        "bearing_deg": round(snap.bearing, 1),
    }


@router.get("/routing/geocode")
async def routing_geocode(q: str = Query(..., min_length=1, max_length=120)):
    engine = get_routing_engine()
    ql = q.strip().lower()
    results: list[dict] = []

    # 1. Local road nodes match (offline-first, instant)
    for n in engine.graph.nodes.values():
        if ql in n.name.lower() or ql in n.id.lower() or ql in n.region.lower():
            results.append({
                "id": n.id,
                "name": n.name,
                "subtitle": f"{n.region} · {n.node_type.title()}",
                "node_id": n.id,
                "lat": n.lat,
                "lon": n.lon,
                "source": "corridor_node",
            })

    # 2. If few local matches, query Nominatim OSM geocoder and snap to road network
    if len(results) < 5:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(
                    "https://nominatim.openstreetmap.org/search",
                    params={"q": f"{q}, India", "format": "jsonv2", "limit": 5},
                    headers={"User-Agent": "SafeMiles/2.4"},
                )
                if r.status_code == 200:
                    for item in r.json():
                        lat = float(item["lat"])
                        lon = float(item["lon"])
                        snap = engine.hmm_matcher.snap_point(lat, lon)
                        edge = engine.graph.edges[snap.edge_id]
                        node_id = edge.u if snap.fraction < 0.5 else edge.v
                        results.append({
                            "id": f"osm_{item['place_id']}",
                            "name": item.get("display_name", q).split(",")[0],
                            "subtitle": f"Near {engine.graph.nodes[node_id].name} · {edge.name}",
                            "node_id": node_id,
                            "lat": round(lat, 6),
                            "lon": round(lon, 6),
                            "source": "osm_geocoder",
                        })
        except Exception:
            pass

    return {"query": q, "results": results[:10]}


@router.get("/routing/reverse")
async def routing_reverse(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    db: AsyncSession = Depends(get_db),
):
    engine = get_routing_engine()
    snap = engine.hmm_matcher.snap_point(lat, lon)
    edge = engine.graph.edges[snap.edge_id]
    node_id = edge.u if snap.fraction < 0.5 else edge.v

    # 1. Check nearby SafeMiles verified roadside shops / POIs within 220m
    merchants = (await db.execute(select(RoadsideMerchant))).scalars().all()
    near_m = within_radius(merchants, lat, lon, 220.0, lambda m: m.latitude, lambda m: m.longitude)
    if near_m:
        m, dist = near_m[0]
        label_map = {
            "PUNCTURE": "Tyre & Puncture Repair",
            "MECHANIC": "Auto Mechanic Shop",
            "CRANE": "Heavy Crane & Towing",
            "CLINIC": "Medical Clinic & Hospital",
        }
        return {
            "kind": "merchant",
            "id": m.id,
            "name": m.business_name,
            "category": m.service_domain.lower(),
            "category_label": label_map.get(m.service_domain, m.service_domain.title()),
            "address": f"{edge.name} · {int(dist)} m from tap",
            "subtitle": f"{label_map.get(m.service_domain, m.service_domain)} · ₹{int(m.callout_fee_standard)}",
            "phone": m.phone_verified,
            "opening_hours": "Open 24 hours" if m.is_24_7 else "Standard hours",
            "website": None,
            "description": f"Verified partner · Rating ★ {m.rating:.1f}",
            "rating": m.rating,
            "fee": m.callout_fee_standard,
            "is_24_7": m.is_24_7,
            "found_poi": True,
            "node_id": node_id,
            "road_name": edge.name,
            "lat": round(m.latitude, 6),
            "lon": round(m.longitude, 6),
        }

    pois = (await db.execute(select(TransitPOI))).scalars().all()
    near_p = within_radius(pois, lat, lon, 220.0, lambda p: p.latitude, lambda p: p.longitude)
    if near_p:
        p, dist = near_p[0]
        return {
            "kind": "poi",
            "id": p.id,
            "name": p.name,
            "category": p.poi_type.lower(),
            "category_label": p.poi_type.replace("_", " ").title(),
            "address": f"{edge.name} · {int(dist)} m from tap",
            "subtitle": p.notes or p.poi_type.replace("_", " ").title(),
            "phone": None,
            "opening_hours": "Open 24 hours" if p.is_24_7 else None,
            "website": None,
            "description": p.notes,
            "is_24_7": p.is_24_7,
            "found_poi": True,
            "node_id": node_id,
            "road_name": edge.name,
            "lat": round(p.latitude, 6),
            "lon": round(p.longitude, 6),
        }

    # 2. Query Nominatim (with extratags & addressdetails) + Photon concurrently for any shop/restaurant/landmark
    place_name = f"{edge.name}"
    subtitle = f"{engine.graph.nodes[node_id].name} · {edge.name}"
    category = "place"
    category_label = "Roadside Stop"
    address = subtitle
    phone = None
    opening_hours = None
    website = None
    description = None
    found_poi = False
    out_lat, out_lon = lat, lon

    async def _fetch_nom(client: httpx.AsyncClient):
        try:
            r = await client.get(
                "https://nominatim.openstreetmap.org/reverse",
                params={"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 18, "extratags": 1, "addressdetails": 1},
                headers={"User-Agent": "SafeMiles/2.4"},
            )
            return r.json() if r.status_code == 200 else None
        except Exception:
            return None

    async def _fetch_photon(client: httpx.AsyncClient):
        try:
            r = await client.get(
                "https://photon.komoot.io/reverse",
                params={"lat": lat, "lon": lon},
                headers={"User-Agent": "SafeMiles/2.4"},
            )
            return r.json() if r.status_code == 200 else None
        except Exception:
            return None

    async with httpx.AsyncClient(timeout=3.5) as client:
        nom_data, photon_data = await asyncio.gather(_fetch_nom(client), _fetch_photon(client))

    if nom_data:
        addr = nom_data.get("address") or {}
        sub_parts = [
            p for p in [
                addr.get("road") or addr.get("pedestrian"),
                addr.get("suburb") or addr.get("neighbourhood") or addr.get("residential"),
                addr.get("city") or addr.get("town") or addr.get("village") or addr.get("state_district"),
                addr.get("postcode"),
            ] if p
        ]
        if sub_parts:
            address = ", ".join(sub_parts[:4])
            subtitle = " · ".join(sub_parts[:3])

        nom_name = (nom_data.get("name") or "").strip()
        nom_cat = (nom_data.get("category") or "").lower()
        nom_type = (nom_data.get("type") or "").lower()
        extras = nom_data.get("extratags") or {}

        if nom_name and nom_cat not in ("highway", "boundary"):
            place_name = nom_name
            category = nom_type or nom_cat or "place"
            category_label = category.replace("_", " ").title()
            phone = extras.get("phone") or extras.get("contact:phone") or extras.get("mobile")
            opening_hours = extras.get("opening_hours")
            website = extras.get("website") or extras.get("contact:website")
            cuisine = extras.get("cuisine")
            desc_parts = [p for p in [cuisine.replace(";", ", ").title() if cuisine else None, extras.get("description")] if p]
            description = " · ".join(desc_parts) if desc_parts else None
            found_poi = True
            if nom_data.get("lat") and nom_data.get("lon"):
                out_lat = float(nom_data["lat"])
                out_lon = float(nom_data["lon"])

    if not found_poi and photon_data:
        feats = photon_data.get("features") or []
        for f in feats:
            props = f.get("properties") or {}
            fname = (props.get("name") or "").strip()
            fkey = (props.get("osm_key") or "").lower()
            fval = (props.get("osm_value") or "").lower()
            if fname and fkey not in ("highway", "boundary"):
                place_name = fname
                category = fval or fkey or "place"
                category_label = category.replace("_", " ").title()
                p_parts = [p for p in [props.get("street"), props.get("locality") or props.get("district"), props.get("city")] if p]
                if p_parts:
                    address = ", ".join(p_parts)
                    subtitle = " · ".join(p_parts[:3])
                coords = (f.get("geometry") or {}).get("coordinates") or []
                if len(coords) >= 2:
                    out_lon, out_lat = float(coords[0]), float(coords[1])
                found_poi = True
                break

    if not found_poi and nom_data:
        disp = (nom_data.get("name") or (nom_data.get("display_name") or "").split(",")[0]).strip()
        if disp:
            place_name = disp
        category_label = "Street / Area"

    return {
        "kind": "place",
        "name": place_name,
        "category": category,
        "category_label": category_label,
        "address": address,
        "subtitle": subtitle,
        "phone": phone,
        "opening_hours": opening_hours,
        "website": website,
        "description": description,
        "found_poi": found_poi,
        "node_id": node_id,
        "road_name": edge.name,
        "lat": round(out_lat, 6),
        "lon": round(out_lon, 6),
    }


_PLACES_CACHE: dict[str, tuple[float, list[dict]]] = {}
_CATEGORY_TAGS = {
    "all": ["[restaurant]", "[supermarket]", "[pharmacy]", "[fuel]", "[atm]"],
    "restaurant": ["[restaurant]", "[cafe]", "[fast_food]"],
    "shop": ["[supermarket]", "[convenience]", "[bakery]", "[department_store]"],
    "pharmacy": ["[pharmacy]"],
    "hospital": ["[hospital]", "[clinic]"],
    "fuel": ["[fuel]"],
    "atm": ["[atm]", "[bank]"],
    "car_repair": ["[car_repair]"],
}


@router.get("/places/nearby")
async def places_nearby_viewport(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    category: str = Query("all"),
    span_deg: float = Query(0.015, ge=0.004, le=0.06),
):
    """Fetch real-world shops, restaurants, pharmacies, hospitals, fuel & ATMs in viewbox."""
    cat_key = category.lower() if category.lower() in _CATEGORY_TAGS else "all"
    cell_key = f"{cat_key}:{round(lat, 2)}:{round(lon, 2)}:{round(span_deg, 2)}"
    now = time.time()
    cached = _PLACES_CACHE.get(cell_key)
    if cached and (now - cached[0]) < 300.0:
        return {"category": cat_key, "places": cached[1]}

    tags = _CATEGORY_TAGS[cat_key]
    vb = f"{lon - span_deg},{lat + span_deg},{lon + span_deg},{lat - span_deg}"

    async def _query_tag(client: httpx.AsyncClient, qtag: str) -> list[dict]:
        try:
            r = await client.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": qtag,
                    "viewbox": vb,
                    "bounded": 1,
                    "format": "jsonv2",
                    "extratags": 1,
                    "addressdetails": 1,
                    "limit": 12 if cat_key != "all" else 6,
                },
                headers={"User-Agent": "SafeMiles/2.4"},
            )
            return r.json() if r.status_code == 200 else []
        except Exception:
            return []

    places: list[dict] = []
    seen: set[str] = set()
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            batches = await asyncio.gather(*[_query_tag(client, t) for t in tags])
        for batch in batches:
            for item in batch:
                p_lat = float(item["lat"])
                p_lon = float(item["lon"])
                t = (item.get("type") or item.get("category") or "place").lower()
                raw_name = (item.get("name") or "").strip()
                if not raw_name:
                    raw_name = t.replace("_", " ").title()
                dedup = f"{raw_name.lower()}:{round(p_lat, 4)}:{round(p_lon, 4)}"
                if dedup in seen:
                    continue
                seen.add(dedup)
                addr = item.get("address") or {}
                sub_parts = [
                    p for p in [
                        addr.get("road") or addr.get("pedestrian"),
                        addr.get("suburb") or addr.get("neighbourhood") or addr.get("residential"),
                        addr.get("city") or addr.get("town") or addr.get("village"),
                        addr.get("postcode"),
                    ] if p
                ]
                extras = item.get("extratags") or {}
                cuisine = extras.get("cuisine")
                desc_parts = [p for p in [cuisine.replace(";", ", ").title() if cuisine else None, extras.get("description")] if p]
                places.append({
                    "kind": "osm_place",
                    "id": f"osm_{item.get('place_id')}",
                    "name": raw_name,
                    "category": t,
                    "category_label": t.replace("_", " ").title(),
                    "address": ", ".join(sub_parts[:4]) if sub_parts else item.get("display_name", ""),
                    "subtitle": " · ".join(sub_parts[:3]) if sub_parts else t.replace("_", " ").title(),
                    "phone": extras.get("phone") or extras.get("contact:phone") or extras.get("mobile"),
                    "opening_hours": extras.get("opening_hours"),
                    "website": extras.get("website") or extras.get("contact:website"),
                    "description": " · ".join(desc_parts) if desc_parts else None,
                    "lat": round(p_lat, 6),
                    "lon": round(p_lon, 6),
                    "distance_m": round(haversine_m(lat, lon, p_lat, p_lon), 1),
                })
    except Exception:
        pass

    places.sort(key=lambda x: x["distance_m"])
    places = places[:32]
    _PLACES_CACHE[cell_key] = (now, places)
    return {"category": cat_key, "places": places}


@router.post("/risk/predict")
async def predict_road_risk(body: RiskTelemetryRequest):
    predictor = get_risk_predictor()
    return predictor.predict_point(
        lat=body.lat,
        lon=body.lon,
        speed_kmh=body.speed_kmh,
        weather=body.weather,
        visibility_m=body.visibility_m,
        is_night=body.is_night,
        curvature_deg=body.curvature_deg,
    )


@router.post("/risk/route")
async def predict_route_risk(body: RiskRouteRequest):
    predictor = get_risk_predictor()
    return predictor.score_route(
        geometry=body.geometry,
        speed_kmh=body.speed_kmh,
        weather=body.weather,
        visibility_m=body.visibility_m,
        is_night=body.is_night,
    )
