"""Unified SafeMiles Routing Engine combining all 4 algorithm families."""

from __future__ import annotations

import math
import time

from app.routing.core_search import (
    APSPTable,
    astar,
    bellman_ford,
    bidirectional_astar,
    bidirectional_dijkstra,
    build_floyd_warshall_table,
    build_johnsons_table,
    dijkstra,
    query_apsp_table,
)
from app.routing.graph import RoadGraph, RouteResult, build_safemiles_road_network
from app.routing.multipath import (
    all_possible_paths,
    penalty_alternative_paths,
    plateau_via_node_paths,
    yens_k_shortest,
)
from app.routing.positioning_traffic import (
    HMMMapMatcher,
    STGNNTrafficPredictor,
    dynamic_reroute,
    tdsp_dijkstra,
)
from app.routing.preprocessing import (
    ALTIndex,
    ContractionHierarchies,
    CustomizableContractionHierarchies,
    CustomizableRoutePlanning,
    HubLabelingIndex,
    TransitNodeRoutingIndex,
)


class RoutingEngine:
    """Singleton orchestrator holding the road graph and all precomputed routing indexes."""

    def __init__(self) -> None:
        self.graph: RoadGraph = build_safemiles_road_network()
        self.fw_table: APSPTable = build_floyd_warshall_table(self.graph)
        self.johnsons_table: APSPTable = build_johnsons_table(self.graph)
        self.ch = ContractionHierarchies(self.graph)
        self.cch = CustomizableContractionHierarchies(self.graph)
        self.crp = CustomizableRoutePlanning(self.graph, max_cell_size=7)
        self.alt = ALTIndex(self.graph, num_landmarks=6)
        self.hub_labeling = HubLabelingIndex(self.graph)
        self.tnr = TransitNodeRoutingIndex(self.graph, num_transit_nodes=14)
        self.hmm_matcher = HMMMapMatcher(self.graph)
        self.gnn = STGNNTrafficPredictor(self.graph)

    def resolve_endpoint(
        self,
        node_id: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
    ) -> tuple[str, dict | None]:
        if node_id and node_id in self.graph.nodes:
            n = self.graph.nodes[node_id]
            return node_id, {"node_id": node_id, "name": n.name, "lat": n.lat, "lon": n.lon, "offset_m": 0.0}
        if lat is not None and lon is not None:
            snap = self.hmm_matcher.snap_point(lat, lon)
            edge = self.graph.edges[snap.edge_id]
            chosen = edge.u if snap.fraction < 0.5 else edge.v
            n = self.graph.nodes[chosen]
            return chosen, {
                "node_id": chosen,
                "name": n.name,
                "snapped_edge": snap.edge_id,
                "snapped_road": edge.name,
                "lat": round(snap.lat, 6),
                "lon": round(snap.lon, 6),
                "offset_m": round(snap.distance_m, 2),
            }
        raise ValueError("Must provide valid node_id or (lat, lon)")

    def _gnn_multipliers(self, hour_of_day: float, rain_mm_hr: float, live_incidents: dict[str, float] | None = None) -> dict[str, float]:
        net = self.gnn.predict_network(hour_of_day, rain_mm_hr)
        mults = {eid: info["congestion_multiplier"] for eid, info in net.items()}
        if live_incidents:
            for eid, fac in live_incidents.items():
                mults[eid] = mults.get(eid, 1.0) * fac
        return mults

    def run_single(
        self,
        src: str,
        dst: str,
        algorithm: str = "astar",
        weight_mode: str = "time",
        departure_hour: float = 9.0,
        rain_mm_hr: float = 0.0,
        use_gnn: bool = False,
        live_incidents: dict[str, float] | None = None,
        closed_edges: set[str] | None = None,
        avoid_hazards: bool = False,
    ) -> RouteResult:
        traffic_mults = self._gnn_multipliers(departure_hour, rain_mm_hr, live_incidents) if (use_gnn or live_incidents) else None
        has_dynamic = bool(traffic_mults or closed_edges or avoid_hazards or weight_mode != "time")

        alg = algorithm.lower()
        if alg == "dijkstra":
            return dijkstra(self.graph, src, dst, weight_mode, traffic_mults, closed_edges, avoid_hazards)
        if alg == "astar":
            return astar(self.graph, src, dst, weight_mode, traffic_mults, closed_edges, avoid_hazards)
        if alg == "bidirectional_dijkstra":
            return bidirectional_dijkstra(self.graph, src, dst, weight_mode, traffic_mults, closed_edges, avoid_hazards)
        if alg == "bidirectional_astar":
            return bidirectional_astar(self.graph, src, dst, weight_mode, traffic_mults, closed_edges, avoid_hazards)
        if alg == "bellman_ford":
            return bellman_ford(self.graph, src, dst, weight_mode, traffic_mults, closed_edges, avoid_hazards)
        if alg == "floyd_warshall":
            if has_dynamic:
                tbl = build_floyd_warshall_table(self.graph, weight_mode, traffic_mults, closed_edges, avoid_hazards)
                return query_apsp_table(self.graph, tbl, src, dst, traffic_mults)
            return query_apsp_table(self.graph, self.fw_table, src, dst)
        if alg == "johnsons":
            if has_dynamic:
                tbl = build_johnsons_table(self.graph, weight_mode, traffic_mults, closed_edges, avoid_hazards)
                return query_apsp_table(self.graph, tbl, src, dst, traffic_mults)
            return query_apsp_table(self.graph, self.johnsons_table, src, dst)
        if alg == "contraction_hierarchies":
            if has_dynamic:
                return bidirectional_dijkstra(self.graph, src, dst, weight_mode, traffic_mults, closed_edges, avoid_hazards)
            return self.ch.query(src, dst)
        if alg == "cch":
            if traffic_mults or closed_edges:
                self.cch.customize(traffic_mults, closed_edges)
            res = self.cch.query(src, dst, traffic_mults)
            if traffic_mults or closed_edges:
                self.cch.customize()  # restore default customization
            return res
        if alg == "crp":
            if traffic_mults or closed_edges:
                self.crp.customize(traffic_mults, closed_edges)
            res = self.crp.query(src, dst, traffic_mults, closed_edges)
            if traffic_mults or closed_edges:
                self.crp.customize()
            return res
        if alg == "alt":
            return self.alt.query(src, dst, traffic_mults, closed_edges)
        if alg == "hub_labeling":
            return self.hub_labeling.query(src, dst)
        if alg == "transit_node_routing":
            return self.tnr.query(src, dst)
        if alg == "tdsp":
            return tdsp_dijkstra(self.graph, src, dst, departure_hour, rain_mm_hr, live_incidents, closed_edges)
        if alg == "gnn_weighted":
            gnn_mults = self._gnn_multipliers(departure_hour, rain_mm_hr, live_incidents)
            res = astar(self.graph, src, dst, "time", gnn_mults, closed_edges, avoid_hazards)
            res.algorithm = "gnn_weighted"
            return res
        if alg == "yens_k_shortest":
            paths = yens_k_shortest(self.graph, src, dst, k=1, weight_mode=weight_mode, traffic_mults=traffic_mults, closed_edges=closed_edges)
            return paths[0] if paths else dijkstra(self.graph, src, dst)
        if alg == "penalty":
            paths = penalty_alternative_paths(self.graph, src, dst, k=1, weight_mode=weight_mode, traffic_mults=traffic_mults, closed_edges=closed_edges)
            return paths[0] if paths else dijkstra(self.graph, src, dst)
        if alg == "plateau":
            paths = plateau_via_node_paths(self.graph, src, dst, k=1, weight_mode=weight_mode, traffic_mults=traffic_mults, closed_edges=closed_edges)
            return paths[0] if paths else dijkstra(self.graph, src, dst)
        raise ValueError(f"Unknown algorithm: {algorithm}")

    def compute_multi_paths(
        self,
        src: str,
        dst: str,
        method: str = "all",
        max_paths: int = 12,
        max_stretch: float = 1.85,
        departure_hour: float = 9.0,
        rain_mm_hr: float = 0.0,
        use_gnn: bool = True,
        live_incidents: dict[str, float] | None = None,
        closed_edges: set[str] | None = None,
    ) -> list[dict]:
        traffic_mults = self._gnn_multipliers(departure_hour, rain_mm_hr, live_incidents) if use_gnn else live_incidents

        m = method.lower()
        if m == "yens":
            routes = yens_k_shortest(self.graph, src, dst, k=max_paths, traffic_mults=traffic_mults, closed_edges=closed_edges)
        elif m == "penalty":
            routes = penalty_alternative_paths(self.graph, src, dst, k=max_paths, traffic_mults=traffic_mults, closed_edges=closed_edges)
        elif m == "plateau":
            routes = plateau_via_node_paths(self.graph, src, dst, k=max_paths, max_stretch=max_stretch, traffic_mults=traffic_mults, closed_edges=closed_edges)
        else:
            routes = all_possible_paths(
                self.graph,
                src,
                dst,
                max_paths=max_paths,
                max_stretch=max_stretch,
                traffic_mults=traffic_mults,
                closed_edges=closed_edges,
            )

        enriched: list[dict] = []
        for r in routes:
            gnn_eta = self.gnn.predict_route_eta(r.edge_ids, departure_hour, rain_mm_hr)
            enriched.append({
                "route": r,
                "gnn_eta": gnn_eta,
            })
        return enriched

    def benchmark_all(self, src: str, dst: str) -> dict:
        """Benchmark all Core & Preprocessing algorithms on the same (src, dst) query."""
        specs = [
            ("dijkstra", "Core Shortest-Path"),
            ("astar", "Core Shortest-Path"),
            ("bidirectional_dijkstra", "Core Shortest-Path"),
            ("bidirectional_astar", "Core Shortest-Path"),
            ("bellman_ford", "Core Shortest-Path"),
            ("floyd_warshall", "Classical APSP"),
            ("johnsons", "Classical APSP"),
            ("contraction_hierarchies", "Speed-Up Preprocessing"),
            ("cch", "Customizable Preprocessing"),
            ("crp", "Customizable Preprocessing"),
            ("alt", "Speed-Up Preprocessing"),
            ("hub_labeling", "Speed-Up Preprocessing"),
            ("transit_node_routing", "Speed-Up Preprocessing"),
            ("tdsp", "Traffic / Time-Dependent"),
            ("gnn_weighted", "ML / GNN ETA"),
        ]
        baseline = dijkstra(self.graph, src, dst)
        rows = []
        for alg, group in specs:
            res = self.run_single(src, dst, algorithm=alg)
            rows.append({
                "algorithm": alg,
                "group": group,
                "found": res.found,
                "cost": res.cost,
                "distance_m": res.distance_m,
                "duration_s": res.duration_s,
                "hops": len(res.edge_ids),
                "explored_nodes": res.explored_nodes,
                "relaxations": res.relaxations,
                "query_time_ms": res.query_time_ms,
                "preprocessing_time_ms": res.preprocessing_time_ms,
                "optimal_match": abs(res.cost - baseline.cost) < 1e-2 if alg not in ("tdsp", "gnn_weighted") else None,
                "metadata": res.metadata,
            })
        return {
            "src": src,
            "dst": dst,
            "graph_nodes": len(self.graph.nodes),
            "graph_edges": len(self.graph.edges),
            "baseline_cost_s": baseline.cost,
            "results": rows,
        }

    def reroute(
        self,
        current_lat: float,
        current_lon: float,
        dst: str,
        departure_hour: float = 9.0,
        rain_mm_hr: float = 0.0,
        live_incidents: dict[str, float] | None = None,
        closed_edges: set[str] | None = None,
    ) -> dict:
        return dynamic_reroute(
            self.graph,
            self.hmm_matcher,
            current_lat,
            current_lon,
            dst,
            departure_hour=departure_hour,
            rain_mm_hr=rain_mm_hr,
            live_incidents=live_incidents,
            closed_edges=closed_edges,
        )


_ENGINE: RoutingEngine | None = None


def get_routing_engine() -> RoutingEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = RoutingEngine()
    return _ENGINE
