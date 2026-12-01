"""Group 4: Positioning, Map Matching, & Traffic/ETA Algorithms.

Implements:
- HMM Map Matching with Viterbi decoding (Newson & Krumm, 2009)
- Time-Dependent Shortest Path (TDSP) & Dynamic Rerouting (FIFO-consistent time-varying weights)
- Spatio-Temporal Graph Neural Network (ST-GNN) Traffic & ETA Predictor in NumPy
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field

import numpy as np

from app.geo import bearing_deg, haversine_m
from app.routing.core_search import dijkstra
from app.routing.graph import RoadEdge, RoadGraph, RouteResult


# ---------------------------------------------------------------------------
# 1. Geometry Projection & HMM Viterbi Map Matching
# ---------------------------------------------------------------------------

@dataclass
class SnapCandidate:
    edge_id: str
    lat: float
    lon: float
    distance_m: float
    fraction: float  # 0..1 along edge geometry
    bearing: float


def project_point_on_polyline(lat: float, lon: float, coords: list[list[float]]) -> tuple[float, float, float, float, float]:
    """
    Project (lat, lon) onto polyline [[lon, lat], ...].
    Returns (proj_lat, proj_lon, dist_m, fraction_0_1, tangent_bearing_deg).
    """
    if not coords:
        return lat, lon, math.inf, 0.0, 0.0
    if len(coords) == 1:
        d = haversine_m(lat, lon, coords[0][1], coords[0][0])
        return coords[0][1], coords[0][0], d, 0.0, 0.0

    cos_lat = math.cos(math.radians(lat))
    m_per_deg_lat = 111_132.0
    m_per_deg_lon = 111_320.0 * max(0.1, cos_lat)

    seg_lengths: list[float] = []
    total_len = 0.0
    for i in range(len(coords) - 1):
        sl = haversine_m(coords[i][1], coords[i][0], coords[i + 1][1], coords[i + 1][0])
        seg_lengths.append(sl)
        total_len += sl
    total_len = max(1.0, total_len)

    best_d = math.inf
    best_lat = coords[0][1]
    best_lon = coords[0][0]
    best_frac = 0.0
    best_brg = 0.0
    cum_len = 0.0

    for i in range(len(coords) - 1):
        lon1, lat1 = coords[i]
        lon2, lat2 = coords[i + 1]
        dx = (lon2 - lon1) * m_per_deg_lon
        dy = (lat2 - lat1) * m_per_deg_lat
        px = (lon - lon1) * m_per_deg_lon
        py = (lat - lat1) * m_per_deg_lat
        denom = dx * dx + dy * dy
        t = 0.0 if denom < 1e-9 else max(0.0, min(1.0, (px * dx + py * dy) / denom))
        plat = lat1 + (lat2 - lat1) * t
        plon = lon1 + (lon2 - lon1) * t
        d = haversine_m(lat, lon, plat, plon)
        if d < best_d:
            best_d = d
            best_lat = plat
            best_lon = plon
            best_frac = (cum_len + seg_lengths[i] * t) / total_len
            best_brg = bearing_deg(lat1, lon1, lat2, lon2)
        cum_len += seg_lengths[i]

    return best_lat, best_lon, best_d, best_frac, best_brg


class HMMMapMatcher:
    """
    Hidden Markov Model Map Matching with Viterbi decoding (Newson & Krumm, 2009):
    - Emission likelihood: N(0, sigma_z) on orthogonal projection distance
    - Transition likelihood: Exp(1 / beta) on |d_route(x_{t-1}, x_t) - d_great_circle(z_{t-1}, z_t)|
    """

    def __init__(self, graph: RoadGraph, sigma_z_m: float = 35.0, beta_m: float = 120.0) -> None:
        self.graph = graph
        self.sigma_z = sigma_z_m
        self.beta = beta_m
        # Precompute node-to-node shortest distance matrix (meters) for fast transition checks
        self._node_dist_m: dict[tuple[str, str], float] = {}
        self._node_path_edges: dict[tuple[str, str], list[str]] = {}
        self._build_distance_cache()

    def _build_distance_cache(self) -> None:
        for src in self.graph.nodes:
            dist: dict[str, float] = {src: 0.0}
            p_node: dict[str, str] = {}
            p_edge: dict[str, str] = {}
            pq: list[tuple[float, str]] = [(0.0, src)]
            vis: set[str] = set()
            while pq:
                du, u = heapq.heappop(pq)
                if u in vis:
                    continue
                vis.add(u)
                for e in self.graph.adj.get(u, ()):
                    nd = du + e.length_m
                    if nd < dist.get(e.v, math.inf):
                        dist[e.v] = nd
                        p_node[e.v] = u
                        p_edge[e.v] = e.id
                        heapq.heappush(pq, (nd, e.v))
            for dst, d in dist.items():
                self._node_dist_m[(src, dst)] = d
                if src == dst:
                    self._node_path_edges[(src, dst)] = []
                else:
                    edges: list[str] = []
                    cur = dst
                    while cur != src:
                        edges.append(p_edge[cur])
                        cur = p_node[cur]
                    edges.reverse()
                    self._node_path_edges[(src, dst)] = edges

    def candidates(self, lat: float, lon: float, max_candidates: int = 6, max_radius_m: float = 12000.0) -> list[SnapCandidate]:
        cands: list[SnapCandidate] = []
        for eid, e in self.graph.edges.items():
            plat, plon, dist_m, frac, brg = project_point_on_polyline(lat, lon, e.geometry)
            if dist_m <= max_radius_m:
                cands.append(SnapCandidate(edge_id=eid, lat=plat, lon=plon, distance_m=dist_m, fraction=frac, bearing=brg))
        cands.sort(key=lambda c: c.distance_m)
        return cands[:max_candidates]

    def snap_point(self, lat: float, lon: float) -> SnapCandidate:
        cands = self.candidates(lat, lon, max_candidates=1, max_radius_m=500_000.0)
        return cands[0]

    def _route_distance(self, a: SnapCandidate, b: SnapCandidate) -> tuple[float, list[str]]:
        ea = self.graph.edges[a.edge_id]
        eb = self.graph.edges[b.edge_id]
        if a.edge_id == b.edge_id:
            if b.fraction >= a.fraction:
                return (b.fraction - a.fraction) * ea.length_m, [a.edge_id]
            # Going backward on same edge requires turnaround via nodes
            d_turn = (1.0 - a.fraction) * ea.length_m + self._node_dist_m.get((ea.v, eb.u), math.inf) + b.fraction * eb.length_m
            mid = self._node_path_edges.get((ea.v, eb.u), [])
            return d_turn, [a.edge_id] + mid + [b.edge_id]

        d_mid = self._node_dist_m.get((ea.v, eb.u), math.inf)
        if math.isinf(d_mid):
            return math.inf, []
        total = (1.0 - a.fraction) * ea.length_m + d_mid + b.fraction * eb.length_m
        mid_edges = self._node_path_edges.get((ea.v, eb.u), [])
        return total, [a.edge_id] + mid_edges + [b.edge_id]

    def match_trace(self, gps_points: list[tuple[float, float]]) -> dict:
        """
        Run Viterbi HMM Map Matching over a noisy GPS trace [(lat, lon), ...].
        Returns snapped coordinates, matched road edges, continuous road polyline, and diagnostics.
        """
        t0 = time.perf_counter()
        if not gps_points:
            return {"matched_points": [], "edge_sequence": [], "geometry": [], "query_time_ms": 0.0}

        obs_cands: list[list[SnapCandidate]] = []
        for lat, lon in gps_points:
            c = self.candidates(lat, lon, max_candidates=6, max_radius_m=50_000.0)
            if not c:
                c = [self.snap_point(lat, lon)]
            obs_cands.append(c)

        def emission_logp(dist_m: float) -> float:
            z = dist_m / self.sigma_z
            return -0.5 * z * z - math.log(math.sqrt(2.0 * math.pi) * self.sigma_z)

        def transition_logp(d_gc: float, d_route: float, same_dir_penalty: float = 0.0) -> float:
            if math.isinf(d_route):
                return -1e6
            diff = abs(d_route - d_gc)
            return -(diff / self.beta) - math.log(self.beta) - same_dir_penalty

        # Viterbi DP in log-probability space
        dp: list[list[float]] = []
        back: list[list[int]] = []

        dp.append([emission_logp(c.distance_m) for c in obs_cands[0]])
        back.append([-1] * len(obs_cands[0]))

        for t in range(1, len(gps_points)):
            z_prev = gps_points[t - 1]
            z_curr = gps_points[t]
            d_gc = haversine_m(z_prev[0], z_prev[1], z_curr[0], z_curr[1])
            row_dp: list[float] = []
            row_bk: list[int] = []

            for j, cj in enumerate(obs_cands[t]):
                em = emission_logp(cj.distance_m)
                best_val = -math.inf
                best_i = 0
                for i, ci in enumerate(obs_cands[t - 1]):
                    d_rt, _ = self._route_distance(ci, cj)
                    # Penalize flipping direction on opposite edge unless needed
                    rev_pen = 0.0
                    if ci.edge_id != cj.edge_id and ci.edge_id[:-4] == cj.edge_id[:-4]:
                        rev_pen = 4.5
                    tr = transition_logp(d_gc, d_rt, rev_pen)
                    val = dp[t - 1][i] + tr + em
                    if val > best_val:
                        best_val = val
                        best_i = i
                row_dp.append(best_val)
                row_bk.append(best_i)
            dp.append(row_dp)
            back.append(row_bk)

        # Backtrack Viterbi path
        chosen_idx = [0] * len(gps_points)
        chosen_idx[-1] = max(range(len(dp[-1])), key=lambda k: dp[-1][k])
        for t in range(len(gps_points) - 1, 0, -1):
            chosen_idx[t - 1] = back[t][chosen_idx[t]]

        chosen: list[SnapCandidate] = [obs_cands[t][chosen_idx[t]] for t in range(len(gps_points))]

        # Stitch continuous edge sequence along matched points
        stitched_edges: list[str] = []
        for t in range(len(chosen)):
            if t == 0:
                stitched_edges.append(chosen[0].edge_id)
            else:
                _, seg_edges = self._route_distance(chosen[t - 1], chosen[t])
                for eid in seg_edges:
                    if not stitched_edges or stitched_edges[-1] != eid:
                        stitched_edges.append(eid)

        # Build trimmed on-road polyline from first snapped point to last snapped point
        geom = self.graph.assemble_geometry(stitched_edges)
        raw_errors = [c.distance_m for c in chosen]
        dt_ms = (time.perf_counter() - t0) * 1000.0

        return {
            "algorithm": "hmm_viterbi_map_matching",
            "query_time_ms": round(dt_ms, 4),
            "viterbi_log_likelihood": round(dp[-1][chosen_idx[-1]], 3),
            "mean_gps_snap_offset_m": round(sum(raw_errors) / max(1, len(raw_errors)), 2),
            "max_gps_snap_offset_m": round(max(raw_errors), 2),
            "edge_sequence": stitched_edges,
            "road_names": [self.graph.edges[eid].name for eid in stitched_edges],
            "geometry": geom,
            "matched_points": [
                {
                    "raw_lat": gps_points[t][0],
                    "raw_lon": gps_points[t][1],
                    "snapped_lat": round(chosen[t].lat, 6),
                    "snapped_lon": round(chosen[t].lon, 6),
                    "edge_id": chosen[t].edge_id,
                    "road_name": self.graph.edges[chosen[t].edge_id].name,
                    "offset_m": round(chosen[t].distance_m, 2),
                    "fraction": round(chosen[t].fraction, 3),
                    "bearing_deg": round(chosen[t].bearing, 1),
                }
                for t in range(len(chosen))
            ],
        }


# ---------------------------------------------------------------------------
# 2. Time-Dependent Shortest Path (TDSP) & Dynamic Rerouting
# ---------------------------------------------------------------------------

def time_dependent_multiplier(edge: RoadEdge, hour_of_day: float, rain_mm_hr: float = 0.0) -> float:
    """
    FIFO-consistent smooth congestion profile by road class and time of day + weather.
    """
    h = hour_of_day % 24.0
    morning_peak = math.exp(-0.5 * ((h - 9.5) / 1.4) ** 2)
    evening_peak = math.exp(-0.5 * ((h - 18.75) / 1.6) ** 2)
    peak = max(morning_peak, evening_peak)

    class_amp = {
        "URBAN": 0.95,
        "BYPASS": 0.45,
        "NH": 0.35,
        "SH": 0.25,
        "GHAT": 0.40,
        "EXPRESSWAY": 0.22,
    }.get(edge.road_class, 0.30)

    # Heavy rain disproportionately slows ghats and high-curvature roads
    rain_factor = 0.0
    if rain_mm_hr > 2.0:
        rain_factor = min(0.85, (rain_mm_hr / 35.0) * (0.35 + edge.curvature * 0.9 + edge.hazard_risk * 0.4))

    return 1.0 + peak * class_amp + rain_factor


def tdsp_dijkstra(
    graph: RoadGraph,
    src: str,
    dst: str,
    departure_hour: float = 9.0,
    rain_mm_hr: float = 0.0,
    live_incidents: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
) -> RouteResult:
    """
    Time-Dependent Shortest Path (TDSP): evaluates edge traversal time at arrival time tau(u).
    """
    t0 = time.perf_counter()
    start_sec = (departure_hour % 24.0) * 3600.0
    arrival_sec: dict[str, float] = {src: start_sec}
    prev_node: dict[str, str] = {}
    prev_edge: dict[str, str] = {}
    pq: list[tuple[float, str]] = [(start_sec, src)]
    vis: set[str] = set()
    relaxations = 0
    edge_mults_used: dict[str, float] = {}

    while pq:
        tau_u, u = heapq.heappop(pq)
        if u in vis:
            continue
        vis.add(u)
        if u == dst:
            break
        cur_hour = (tau_u / 3600.0) % 24.0
        for e in graph.adj.get(u, ()):
            if closed_edges and e.id in closed_edges:
                continue
            mult = time_dependent_multiplier(e, cur_hour, rain_mm_hr)
            if live_incidents and e.id in live_incidents:
                mult *= live_incidents[e.id]
            dt = e.base_time_s * mult
            arr_v = tau_u + dt
            relaxations += 1
            if arr_v < arrival_sec.get(e.v, math.inf):
                arrival_sec[e.v] = arr_v
                prev_node[e.v] = u
                prev_edge[e.v] = e.id
                edge_mults_used[e.id] = mult
                heapq.heappush(pq, (arr_v, e.v))

    dt_ms = (time.perf_counter() - t0) * 1000.0
    if dst not in arrival_sec:
        return graph.make_route_result("tdsp", [], [], math.inf, len(vis), relaxations, dt_ms)

    nodes = [dst]
    edges: list[str] = []
    cur = dst
    while cur != src:
        edges.append(prev_edge[cur])
        cur = prev_node[cur]
        nodes.append(cur)
    nodes.reverse()
    edges.reverse()

    total_travel_s = arrival_sec[dst] - start_sec
    return graph.make_route_result(
        "tdsp",
        nodes,
        edges,
        total_travel_s,
        explored_nodes=len(vis),
        relaxations=relaxations,
        query_time_ms=dt_ms,
        traffic_mults=edge_mults_used,
        metadata={
            "departure_hour": departure_hour,
            "arrival_hour": round((arrival_sec[dst] / 3600.0) % 24.0, 3),
            "rain_mm_hr": rain_mm_hr,
            "closed_edges_avoided": sorted(closed_edges or ()),
        },
    )


def dynamic_reroute(
    graph: RoadGraph,
    matcher: HMMMapMatcher,
    current_lat: float,
    current_lon: float,
    dst: str,
    departure_hour: float = 9.0,
    rain_mm_hr: float = 0.0,
    live_incidents: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
) -> dict:
    """
    Snaps live vehicle GPS onto road graph and dynamically reroutes around closures,
    traffic incidents, and weather slowdowns using TDSP.
    """
    snap = matcher.snap_point(current_lat, current_lon)
    snapped_edge = graph.edges[snap.edge_id]
    # Start routing from the ahead vertex of the snapped edge (unless closed or near start)
    if closed_edges and snapped_edge.id in closed_edges:
        start_node = snapped_edge.u
    else:
        start_node = snapped_edge.v if snap.fraction > 0.15 else snapped_edge.u
    res = tdsp_dijkstra(
        graph,
        start_node,
        dst,
        departure_hour=departure_hour,
        rain_mm_hr=rain_mm_hr,
        live_incidents=live_incidents,
        closed_edges=closed_edges,
    )
    # Prepend remaining snippet of snapped edge if starting from v
    remaining_len_m = (1.0 - snap.fraction) * snapped_edge.length_m if start_node == snapped_edge.v else 0.0
    remaining_time_s = (
        remaining_len_m / snapped_edge.speed_limit_mps * time_dependent_multiplier(snapped_edge, departure_hour, rain_mm_hr)
    )
    return {
        "snapped": {
            "edge_id": snap.edge_id,
            "road_name": snapped_edge.name,
            "lat": round(snap.lat, 6),
            "lon": round(snap.lon, 6),
            "offset_m": round(snap.distance_m, 2),
            "start_node": start_node,
        },
        "route": res,
        "adjusted_duration_s": round(res.duration_s + remaining_time_s, 1) if res.found else math.inf,
        "adjusted_distance_m": round(res.distance_m + remaining_len_m, 1) if res.found else math.inf,
    }


# ---------------------------------------------------------------------------
# 3. Spatio-Temporal Graph Neural Network (ST-GNN) Traffic & ETA Predictor
# ---------------------------------------------------------------------------

class STGNNTrafficPredictor:
    """
    Pure-NumPy 2-Layer Spatio-Temporal Graph Convolutional Network (GCN + Residual MLP)
    for road-segment congestion prediction & route ETA uncertainty estimation.

    - Line-graph normalized adjacency: A_hat = D^{-1/2} (A + I) D^{-1/2}
    - Spatial message passing aggregates neighboring road segments' geometry, grade,
      curvature, hazard risk, time-of-day Fourier encodings, and rainfall.
    - Fitted at initialization via regularized least-squares on multi-hour corridor telemetry.
    """

    def __init__(self, graph: RoadGraph) -> None:
        self.graph = graph
        self.edge_ids: list[str] = list(graph.edges.keys())
        self.edge_idx: dict[str, int] = {eid: i for i, eid in enumerate(self.edge_ids)}
        self.A_hat: np.ndarray = self._build_line_graph_adj()
        # GCN layer weights (fixed orthogonal-like spatial filters) + calibrated readout head
        rng = np.random.default_rng(42)
        in_dim = 11
        hid_dim = 16
        self.W1 = rng.normal(0.0, 0.35, size=(in_dim, hid_dim))
        self.b1 = np.zeros(hid_dim)
        self.W2 = rng.normal(0.0, 0.30, size=(hid_dim, hid_dim))
        self.b2 = np.zeros(hid_dim)
        self.readout_w: np.ndarray = np.zeros(in_dim + hid_dim + 1)
        self.train_rmse: float = 0.0
        self._fit_corridor_telemetry()

    def _build_line_graph_adj(self) -> np.ndarray:
        m = len(self.edge_ids)
        A = np.eye(m, dtype=np.float64)
        for i, eid_i in enumerate(self.edge_ids):
            ei = self.graph.edges[eid_i]
            # Connect consecutive road segments (incoming->outgoing & junction neighbors)
            for ej in self.graph.adj.get(ei.v, ()):
                j = self.edge_idx[ej.id]
                A[i, j] = 1.0
                A[j, i] = 1.0
            for ej in self.graph.radj.get(ei.u, ()):
                j = self.edge_idx[ej.id]
                A[i, j] = 1.0
                A[j, i] = 1.0
        deg = A.sum(axis=1)
        d_inv_sqrt = np.power(np.maximum(deg, 1.0), -0.5)
        D_inv = np.diag(d_inv_sqrt)
        return D_inv @ A @ D_inv

    def _feature_matrix(self, hour_of_day: float, rain_mm_hr: float) -> np.ndarray:
        angle = 2.0 * math.pi * (hour_of_day % 24.0) / 24.0
        sin_t = math.sin(angle)
        cos_t = math.cos(angle)
        rain_norm = min(1.0, rain_mm_hr / 40.0)
        rows = []
        for eid in self.edge_ids:
            e = self.graph.edges[eid]
            rows.append([
                min(1.0, e.length_m / 60_000.0),
                e.speed_limit_kmh / 100.0,
                1.0 if e.road_class == "EXPRESSWAY" else 0.0,
                1.0 if e.road_class == "GHAT" else 0.0,
                1.0 if e.road_class == "URBAN" else 0.0,
                e.curvature,
                min(1.0, abs(e.elevation_gain_m) / 500.0),
                e.hazard_risk,
                sin_t,
                cos_t,
                rain_norm,
            ])
        return np.array(rows, dtype=np.float64)

    def _gcn_embeddings(self, X: np.ndarray) -> np.ndarray:
        H1 = np.maximum(0.0, self.A_hat @ X @ self.W1 + self.b1)  # ReLU
        H2 = np.tanh(self.A_hat @ H1 @ self.W2 + self.b2) + 0.25 * H1
        return np.hstack([X, H2, np.ones((X.shape[0], 1))])

    def _fit_corridor_telemetry(self) -> None:
        """Calibrate GNN readout weights across synthetic spatio-temporal corridor snapshots."""
        Z_all = []
        y_all = []
        for hr in (2.0, 7.0, 9.5, 13.0, 18.5, 21.5):
            for rain in (0.0, 12.0, 28.0):
                X = self._feature_matrix(hr, rain)
                Z = self._gcn_embeddings(X)
                # Spatially smoothed target congestion multiplier
                raw_mult = np.array([
                    time_dependent_multiplier(self.graph.edges[eid], hr, rain) for eid in self.edge_ids
                ])
                # Include spatial spillover from adjacent segments (real traffic shockwave propagation)
                spatial_mult = 0.72 * raw_mult + 0.28 * (self.A_hat @ raw_mult)
                Z_all.append(Z)
                y_all.append(spatial_mult)

        Z_mat = np.vstack(Z_all)
        y_vec = np.concatenate(y_all)
        reg = 1e-2 * np.eye(Z_mat.shape[1])
        self.readout_w = np.linalg.solve(Z_mat.T @ Z_mat + reg, Z_mat.T @ y_vec)
        preds = Z_mat @ self.readout_w
        self.train_rmse = float(np.sqrt(np.mean((preds - y_vec) ** 2)))

    def predict_network(self, hour_of_day: float = 9.0, rain_mm_hr: float = 0.0) -> dict[str, dict]:
        X = self._feature_matrix(hour_of_day, rain_mm_hr)
        Z = self._gcn_embeddings(X)
        raw_pred = np.clip(Z @ self.readout_w, 1.0, 2.8)
        out: dict[str, dict] = {}
        for i, eid in enumerate(self.edge_ids):
            e = self.graph.edges[eid]
            mult = float(raw_pred[i])
            pred_kmh = e.speed_limit_kmh / mult
            # Epistemic + weather variance estimate
            sigma_ratio = 0.04 + 0.06 * e.hazard_risk + (0.05 if rain_mm_hr > 10 else 0.0)
            out[eid] = {
                "congestion_multiplier": round(mult, 3),
                "predicted_speed_kmh": round(pred_kmh, 1),
                "free_flow_kmh": e.speed_limit_kmh,
                "predicted_time_s": round(e.base_time_s * mult, 1),
                "uncertainty_std_s": round(e.base_time_s * mult * sigma_ratio, 1),
            }
        return out

    def predict_route_eta(
        self,
        edge_ids: list[str],
        hour_of_day: float = 9.0,
        rain_mm_hr: float = 0.0,
    ) -> dict:
        t0 = time.perf_counter()
        net_pred = self.predict_network(hour_of_day, rain_mm_hr)
        free_flow_s = sum(self.graph.edges[eid].base_time_s for eid in edge_ids)
        gnn_eta_s = sum(net_pred[eid]["predicted_time_s"] for eid in edge_ids)
        var_sum = sum(net_pred[eid]["uncertainty_std_s"] ** 2 for eid in edge_ids)
        std_s = math.sqrt(var_sum)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "model": "ST-GNN (2-Layer GCN + Temporal Fourier)",
            "inference_time_ms": round(dt_ms, 3),
            "train_rmse": round(self.train_rmse, 4),
            "free_flow_eta_s": round(free_flow_s, 1),
            "gnn_predicted_eta_s": round(gnn_eta_s, 1),
            "eta_low_s": round(max(free_flow_s * 0.95, gnn_eta_s - 1.64 * std_s), 1),
            "eta_high_s": round(gnn_eta_s + 1.64 * std_s, 1),
            "congestion_index": round(gnn_eta_s / max(1.0, free_flow_s), 3),
            "segment_predictions": [
                {"edge_id": eid, "road_name": self.graph.edges[eid].name, **net_pred[eid]}
                for eid in edge_ids
            ],
        }
