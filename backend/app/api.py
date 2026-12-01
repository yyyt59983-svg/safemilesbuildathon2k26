from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.geo import bearing_deg, haversine_m, trigger_radius_m, within_radius
from app.models import HazardGeofence, RoadsideMerchant, SOSDispatch, TransitPOI, get_db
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


@router.post("/routing/solve", response_model=RouteOut)
async def routing_solve(body: RouteQuery):
    engine = get_routing_engine()
    try:
        src, snap_src = engine.resolve_endpoint(body.src, body.src_lat, body.src_lon)
        dst, snap_dst = engine.resolve_endpoint(body.dst, body.dst_lat, body.dst_lon)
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
    return _serialize_route(res, gnn_eta)


@router.post("/routing/all-paths")
async def routing_all_paths(body: AllPathsQuery):
    engine = get_routing_engine()
    try:
        src, snap_src = engine.resolve_endpoint(body.src, body.src_lat, body.src_lon)
        dst, snap_dst = engine.resolve_endpoint(body.dst, body.dst_lat, body.dst_lon)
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

    return {
        "src": src,
        "dst": dst,
        "snapped_src": snap_src,
        "snapped_dst": snap_dst,
        "method": body.method,
        "total_found": len(items),
        "paths": [_serialize_route(item["route"], item["gnn_eta"]).model_dump() for item in items],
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
                            "lat": round(snap.lat, 6),
                            "lon": round(snap.lon, 6),
                            "source": "osm_geocoder",
                        })
        except Exception:
            pass

    return {"query": q, "results": results[:10]}
