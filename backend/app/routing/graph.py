"""Road network graph model & realistic multi-corridor Western India (Mumbai–Pune–Bengaluru) graph."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from app.geo import bearing_deg, haversine_m


@dataclass(slots=True)
class RoadNode:
    id: str
    name: str
    lat: float
    lon: float
    elevation_m: float = 0.0
    node_type: str = "junction"  # hub | interchange | junction | ghat | toll | city
    region: str = "corridor"


@dataclass(slots=True)
class RoadEdge:
    id: str
    u: str
    v: str
    name: str
    road_class: str  # EXPRESSWAY | NH | SH | GHAT | BYPASS | URBAN
    length_m: float
    speed_limit_kmh: float
    base_time_s: float
    lanes: int = 2
    oneway: bool = False
    elevation_gain_m: float = 0.0
    curvature: float = 0.1  # 0 (straight) .. 1 (hairpin ghat)
    toll_cost: float = 0.0
    hazard_risk: float = 0.0  # 0..1 baseline corridor hazard risk
    geometry: list[list[float]] = field(default_factory=list)  # [[lon, lat], ...]

    @property
    def speed_limit_mps(self) -> float:
        return max(1.0, self.speed_limit_kmh / 3.6)


@dataclass(slots=True)
class TurnInstruction:
    step_index: int
    edge_id: str
    road_name: str
    road_class: str
    maneuver: str  # DEPART | STRAIGHT | SLIGHT_LEFT | SLIGHT_RIGHT | LEFT | RIGHT | SHARP_LEFT | SHARP_RIGHT | MERGE | ARRIVE
    instruction: str
    distance_m: float
    duration_s: float
    lat: float
    lon: float
    bearing_deg: float


@dataclass(slots=True)
class RouteResult:
    algorithm: str
    found: bool
    node_path: list[str]
    edge_ids: list[str]
    cost: float
    distance_m: float
    duration_s: float
    explored_nodes: int = 0
    relaxations: int = 0
    query_time_ms: float = 0.0
    preprocessing_time_ms: float = 0.0
    geometry: list[list[float]] = field(default_factory=list)
    instructions: list[TurnInstruction] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


def polyline_length_m(coords: list[list[float]]) -> float:
    total = 0.0
    for i in range(len(coords) - 1):
        lon1, lat1 = coords[i]
        lon2, lat2 = coords[i + 1]
        total += haversine_m(lat1, lon1, lat2, lon2)
    return total


def _smooth_curve(pts: list[tuple[float, float]], subdivisions: int = 3) -> list[list[float]]:
    """Interpolate intermediate waypoints along a polyline using Catmull-Rom-like smoothing."""
    if len(pts) < 2:
        return [[lon, lat] for lat, lon in pts]
    out: list[list[float]] = []
    for i in range(len(pts) - 1):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(len(pts) - 1, i + 2)]
        for s in range(subdivisions):
            t = s / subdivisions
            t2 = t * t
            t3 = t2 * t
            lat = 0.5 * (
                (2 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
            )
            lon = 0.5 * (
                (2 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
            )
            out.append([round(lon, 6), round(lat, 6)])
    out.append([round(pts[-1][1], 6), round(pts[-1][0], 6)])
    return out


class RoadGraph:
    """Directed weighted multi-attribute road network graph."""

    def __init__(self) -> None:
        self.nodes: dict[str, RoadNode] = {}
        self.edges: dict[str, RoadEdge] = {}
        self.adj: dict[str, list[RoadEdge]] = {}
        self.radj: dict[str, list[RoadEdge]] = {}
        self.max_speed_mps: float = 120.0 / 3.6

    def add_node(self, node: RoadNode) -> None:
        self.nodes[node.id] = node
        self.adj.setdefault(node.id, [])
        self.radj.setdefault(node.id, [])

    def add_edge(self, edge: RoadEdge) -> None:
        self.edges[edge.id] = edge
        self.adj.setdefault(edge.u, []).append(edge)
        self.radj.setdefault(edge.v, []).append(edge)
        self.max_speed_mps = max(self.max_speed_mps, edge.speed_limit_mps)

    def add_bidirectional_segment(
        self,
        seg_id: str,
        u: str,
        v: str,
        name: str,
        road_class: str,
        speed_limit_kmh: float,
        waypoints: list[tuple[float, float]] | None = None,
        lanes: int = 2,
        curvature: float = 0.1,
        toll_cost: float = 0.0,
        hazard_risk: float = 0.0,
        subdivisions: int = 3,
        precomputed_geom: list[list[float]] | None = None,
    ) -> None:
        nu = self.nodes[u]
        nv = self.nodes[v]
        if precomputed_geom and len(precomputed_geom) >= 2:
            geom_fwd = precomputed_geom
        else:
            pts = [(nu.lat, nu.lon)]
            if waypoints:
                pts.extend(waypoints)
            pts.append((nv.lat, nv.lon))
            geom_fwd = _smooth_curve(pts, subdivisions=subdivisions)
        geom_rev = list(reversed(geom_fwd))
        length_m = max(50.0, polyline_length_m(geom_fwd))
        base_time_s = length_m / max(2.0, speed_limit_kmh / 3.6)
        elev_delta = nv.elevation_m - nu.elevation_m

        self.add_edge(
            RoadEdge(
                id=f"{seg_id}_fwd",
                u=u,
                v=v,
                name=name,
                road_class=road_class,
                length_m=length_m,
                speed_limit_kmh=speed_limit_kmh,
                base_time_s=base_time_s,
                lanes=lanes,
                oneway=False,
                elevation_gain_m=elev_delta,
                curvature=curvature,
                toll_cost=toll_cost,
                hazard_risk=hazard_risk,
                geometry=geom_fwd,
            )
        )
        self.add_edge(
            RoadEdge(
                id=f"{seg_id}_rev",
                u=v,
                v=u,
                name=name,
                road_class=road_class,
                length_m=length_m,
                speed_limit_kmh=speed_limit_kmh,
                base_time_s=base_time_s,
                lanes=lanes,
                oneway=False,
                elevation_gain_m=-elev_delta,
                curvature=curvature,
                toll_cost=toll_cost,
                hazard_risk=hazard_risk,
                geometry=geom_rev,
            )
        )

    def edge_cost(
        self,
        edge: RoadEdge,
        weight_mode: str = "time",
        traffic_mults: dict[str, float] | None = None,
        closed_edges: set[str] | None = None,
        avoid_hazards: bool = False,
    ) -> float:
        if closed_edges and edge.id in closed_edges:
            return math.inf
        mult = traffic_mults.get(edge.id, 1.0) if traffic_mults else 1.0
        if weight_mode == "distance":
            return edge.length_m
        if weight_mode == "ev_energy":
            # Signed energy cost (kWh-scaled) for Bellman-Ford / Johnson's negative-weight demo:
            # Uphill consumes extra energy; steep downhill recuperates via regenerative braking!
            base_kwh = (edge.length_m / 1000.0) * 0.15
            elev_kwh = (edge.elevation_gain_m / 100.0) * (0.58 if edge.elevation_gain_m >= 0 else 0.52)
            return base_kwh + elev_kwh
        cost = edge.base_time_s * mult
        if avoid_hazards and edge.hazard_risk > 0:
            cost *= 1.0 + edge.hazard_risk * 0.85
        return cost

    def assemble_geometry(self, edge_ids: Iterable[str]) -> list[list[float]]:
        coords: list[list[float]] = []
        for eid in edge_ids:
            e = self.edges.get(eid)
            if not e:
                continue
            pts = e.geometry or [[self.nodes[e.u].lon, self.nodes[e.u].lat], [self.nodes[e.v].lon, self.nodes[e.v].lat]]
            if not coords:
                coords.extend(pts)
            else:
                coords.extend(pts[1:])
        return coords

    def build_instructions(
        self,
        edge_ids: list[str],
        traffic_mults: dict[str, float] | None = None,
    ) -> list[TurnInstruction]:
        if not edge_ids:
            return []
        steps: list[TurnInstruction] = []
        prev_exit_brg: float | None = None

        for idx, eid in enumerate(edge_ids):
            e = self.edges[eid]
            geom = e.geometry or [[self.nodes[e.u].lon, self.nodes[e.u].lat], [self.nodes[e.v].lon, self.nodes[e.v].lat]]
            entry_brg = bearing_deg(geom[0][1], geom[0][0], geom[1][1], geom[1][0])
            exit_brg = bearing_deg(geom[-2][1], geom[-2][0], geom[-1][1], geom[-1][0])

            if idx == 0:
                maneuver = "DEPART"
                text = f"Head onto {e.name} ({e.road_class.title()})"
            else:
                delta = ((entry_brg - (prev_exit_brg or entry_brg) + 540) % 360) - 180
                prev_e = self.edges[edge_ids[idx - 1]]
                if abs(delta) < 20:
                    if prev_e.name != e.name:
                        maneuver = "MERGE" if e.road_class == "EXPRESSWAY" else "STRAIGHT"
                        text = f"Continue onto {e.name}"
                    else:
                        maneuver = "STRAIGHT"
                        text = f"Stay on {e.name}"
                elif 20 <= delta < 55:
                    maneuver = "SLIGHT_RIGHT"
                    text = f"Keep slight right onto {e.name}"
                elif 55 <= delta < 125:
                    maneuver = "RIGHT"
                    text = f"Turn right onto {e.name}"
                elif delta >= 125:
                    maneuver = "SHARP_RIGHT"
                    text = f"Sharp right hairpin onto {e.name}"
                elif -55 < delta <= -20:
                    maneuver = "SLIGHT_LEFT"
                    text = f"Keep slight left onto {e.name}"
                elif -125 < delta <= -55:
                    maneuver = "LEFT"
                    text = f"Turn left onto {e.name}"
                else:
                    maneuver = "SHARP_LEFT"
                    text = f"Sharp left hairpin onto {e.name}"

            if e.road_class == "GHAT" and idx > 0:
                text += " (Ghat caution)"
            elif e.toll_cost > 0:
                text += f" (Toll ₹{int(e.toll_cost)})"

            mult = traffic_mults.get(eid, 1.0) if traffic_mults else 1.0
            steps.append(
                TurnInstruction(
                    step_index=idx + 1,
                    edge_id=eid,
                    road_name=e.name,
                    road_class=e.road_class,
                    maneuver=maneuver,
                    instruction=text,
                    distance_m=round(e.length_m, 1),
                    duration_s=round(e.base_time_s * mult, 1),
                    lat=geom[0][1],
                    lon=geom[0][0],
                    bearing_deg=round(entry_brg, 1),
                )
            )
            prev_exit_brg = exit_brg

        last_e = self.edges[edge_ids[-1]]
        dst_node = self.nodes[last_e.v]
        steps.append(
            TurnInstruction(
                step_index=len(steps) + 1,
                edge_id=last_e.id,
                road_name=dst_node.name,
                road_class=last_e.road_class,
                maneuver="ARRIVE",
                instruction=f"Arrive at {dst_node.name}",
                distance_m=0.0,
                duration_s=0.0,
                lat=dst_node.lat,
                lon=dst_node.lon,
                bearing_deg=round(prev_exit_brg or 0.0, 1),
            )
        )
        return steps

    def make_route_result(
        self,
        algorithm: str,
        node_path: list[str],
        edge_ids: list[str],
        cost: float,
        explored_nodes: int = 0,
        relaxations: int = 0,
        query_time_ms: float = 0.0,
        preprocessing_time_ms: float = 0.0,
        traffic_mults: dict[str, float] | None = None,
        metadata: dict | None = None,
    ) -> RouteResult:
        if not edge_ids and len(node_path) <= 1:
            return RouteResult(
                algorithm=algorithm,
                found=len(node_path) == 1,
                node_path=node_path,
                edge_ids=[],
                cost=0.0 if node_path else math.inf,
                distance_m=0.0,
                duration_s=0.0,
                explored_nodes=explored_nodes,
                relaxations=relaxations,
                query_time_ms=query_time_ms,
                preprocessing_time_ms=preprocessing_time_ms,
                geometry=[[self.nodes[node_path[0]].lon, self.nodes[node_path[0]].lat]] if node_path else [],
                instructions=[],
                metadata=metadata or {},
            )
        total_dist = sum(self.edges[eid].length_m for eid in edge_ids)
        total_dur = sum(
            self.edges[eid].base_time_s * (traffic_mults.get(eid, 1.0) if traffic_mults else 1.0)
            for eid in edge_ids
        )
        return RouteResult(
            algorithm=algorithm,
            found=True,
            node_path=node_path,
            edge_ids=edge_ids,
            cost=round(cost, 4),
            distance_m=round(total_dist, 1),
            duration_s=round(total_dur, 1),
            explored_nodes=explored_nodes,
            relaxations=relaxations,
            query_time_ms=round(query_time_ms, 4),
            preprocessing_time_ms=round(preprocessing_time_ms, 4),
            geometry=self.assemble_geometry(edge_ids),
            instructions=self.build_instructions(edge_ids, traffic_mults),
            metadata=metadata or {},
        )

    def node_ids(self) -> list[str]:
        return list(self.nodes.keys())

    def nearest_node(self, lat: float, lon: float) -> tuple[str, float]:
        best_id = ""
        best_d = math.inf
        for nid, n in self.nodes.items():
            d = haversine_m(lat, lon, n.lat, n.lon)
            if d < best_d:
                best_d = d
                best_id = nid
        return best_id, best_d


def build_safemiles_road_network() -> RoadGraph:
    """
    Construct the Western India multi-corridor road network (Mumbai–Khopoli–Lonavala–Pune–Satara–Kolhapur–Belgaum–Hubli–Bengaluru)
    with expressways, old NH-48 ghat highways, Tamhini/Mulshi/Amboli scenic bypasses, and arterial connectors.
    """
    g = RoadGraph()

    nodes_data = [
        # Mumbai – Khopoli – Lonavala – Pune dense multi-path corridor
        ("panvel", "Panvel Junction", 18.9894, 73.1175, 14.0, "hub", "MMR"),
        ("chowk", "Chowk NH-48", 18.9120, 73.2410, 42.0, "junction", "Raigad"),
        ("khalapur", "Khalapur Toll Plaza", 18.8540, 73.2850, 68.0, "toll", "Raigad"),
        ("khopoli_expy", "Khopoli Expressway Exit", 18.8200, 73.3200, 82.0, "interchange", "Raigad"),
        ("khopoli_town", "Khopoli Town NH-48", 18.7889, 73.3456, 95.0, "ghat", "Raigad"),
        ("pali", "Pali / Sudhagad Phata", 18.5400, 73.2250, 65.0, "junction", "Raigad"),
        ("bor_tunnel", "Bor Ghat Expy Tunnel", 18.7740, 73.3620, 390.0, "ghat", "Sahyadri"),
        ("khandala_ghat", "Khandala Ghat Hairpin", 18.7579, 73.3752, 540.0, "ghat", "Sahyadri"),
        ("lonavala_expy", "Lonavala Expy Interchange", 18.7620, 73.4040, 622.0, "interchange", "Sahyadri"),
        ("lonavala_town", "Lonavala Market NH-48", 18.7481, 73.4072, 625.0, "junction", "Sahyadri"),
        ("aamby", "Aamby Valley Ridge", 18.6100, 73.3950, 710.0, "ghat", "Sahyadri"),
        ("tamhini", "Tamhini Ghat Crest", 18.4480, 73.4280, 680.0, "ghat", "Sahyadri"),
        ("karla", "Karla / Malavli", 18.7550, 73.4750, 610.0, "junction", "Pune"),
        ("kamshet", "Kamshet Junction", 18.7620, 73.5550, 602.0, "junction", "Pune"),
        ("urse_toll", "Urse Expy Toll", 18.7240, 73.6380, 590.0, "toll", "Pune"),
        ("talegaon", "Talegaon Dabhade", 18.7370, 73.6750, 615.0, "interchange", "Pune"),
        ("somatane", "Somatane Phata", 18.6980, 73.6940, 585.0, "interchange", "Pune"),
        ("chakan", "Chakan Industrial Hub", 18.7606, 73.8636, 610.0, "hub", "Pune"),
        ("dehu_road", "Dehu Road Bypass", 18.6780, 73.7380, 575.0, "interchange", "Pune"),
        ("moshi", "Moshi / Bhosari", 18.6740, 73.8480, 580.0, "junction", "Pune"),
        ("wakad", "Wakad Expressway End", 18.5990, 73.7600, 570.0, "interchange", "Pune"),
        ("pimpri", "Pimpri-Chinchwad NH-48", 18.6298, 73.7997, 572.0, "city", "Pune"),
        ("mulshi", "Mulshi Dam Junction", 18.5010, 73.5150, 615.0, "ghat", "Pune"),
        ("paud", "Paud Road Junction", 18.5280, 73.6120, 595.0, "junction", "Pune"),
        ("chandni_chowk", "Chandni Chowk Bypass", 18.5080, 73.7790, 585.0, "interchange", "Pune"),
        ("shivajinagar", "Pune Shivajinagar", 18.5308, 73.8475, 560.0, "city", "Pune"),
        ("katraj", "Katraj Tunnel NH-48", 18.4470, 73.8580, 640.0, "ghat", "Pune"),
        ("saswad", "Saswad / Dive Ghat", 18.3480, 74.0310, 750.0, "ghat", "Pune"),

        # Pune -> Satara -> Kolhapur -> Belgaum -> Hubli -> Bengaluru axis + parallel highways
        ("shirwal", "Shirwal NH-48", 18.1410, 73.9820, 615.0, "junction", "Satara"),
        ("wai", "Wai / Panchgani Phata", 17.9540, 73.8920, 718.0, "ghat", "Satara"),
        ("khambatki", "Khambatki Ghat", 18.0200, 73.9850, 790.0, "ghat", "Satara"),
        ("satara", "Satara Bypass", 17.6805, 74.0183, 742.0, "city", "Satara"),
        ("karad", "Karad NH-48", 17.2890, 74.1810, 575.0, "hub", "Satara"),
        ("vita", "Vita / Kadegaon SH", 17.2720, 74.5360, 630.0, "junction", "Sangli"),
        ("sangli", "Sangli / Miraj", 16.8524, 74.5815, 549.0, "city", "Sangli"),
        ("kolhapur", "Kolhapur NH-48", 16.7050, 74.2433, 569.0, "city", "Kolhapur"),
        ("radhanagari", "Radhanagari SH", 16.4120, 73.9920, 610.0, "ghat", "Kolhapur"),
        ("nipani", "Nipani NH-48", 16.3970, 74.3820, 625.0, "junction", "Belgaum"),
        ("amboli", "Amboli Ghat Corridor", 15.9620, 74.0040, 690.0, "ghat", "Sindhudurg"),
        ("belgaum", "Belgaum NH-48", 15.8497, 74.4977, 751.0, "city", "Belgaum"),
        ("saundatti", "Saundatti / Bailhongal SH", 15.7640, 75.1180, 650.0, "junction", "Belgaum"),
        ("dharwad", "Dharwad Bypass", 15.4589, 75.0078, 750.0, "interchange", "Dharwad"),
        ("hubli", "Hubli NH-48", 15.3647, 75.1240, 671.0, "city", "Dharwad"),
        ("haveri", "Haveri NH-48", 14.7950, 75.4040, 572.0, "junction", "Haveri"),
        ("davangere", "Davangere NH-48", 14.4644, 75.9218, 602.0, "city", "Davangere"),
        ("chitradurga", "Chitradurga NH-48", 14.2260, 76.4000, 732.0, "city", "Chitradurga"),
        ("hiriyur", "Hiriyur SH Connector", 13.9430, 76.6160, 630.0, "junction", "Chitradurga"),
        ("tumkur", "Tumkur NH-48", 13.3409, 77.1010, 822.0, "city", "Tumkur"),
        ("nelamangala", "Nelamangala Expy Gate", 13.0990, 77.3940, 895.0, "interchange", "Bengaluru"),
        ("nice_tumakuru", "NICE Road Tumakuru Toll", 13.0642, 77.4765, 905.0, "toll", "Bengaluru"),
        ("bengaluru", "Bengaluru Majestic", 12.9716, 77.5946, 920.0, "city", "Bengaluru"),
        ("kengeri_toll", "Mysore Road Toll Booth", 12.8936, 77.4728, 860.0, "toll", "Bengaluru"),
        ("electronic_city", "Electronic City Elevated Toll", 12.8452, 77.6632, 910.0, "toll", "Bengaluru"),
        ("mysuru", "Mysuru Ring Road", 12.2958, 76.6394, 763.0, "city", "Mysuru"),
        ("hassan", "Hassan NH-75", 13.0033, 76.1004, 934.0, "hub", "Hassan"),
        ("charmadi", "Charmadi Ghat Pass", 13.0762, 75.4425, 840.0, "ghat", "Dakshina Kannada"),
        ("mangaluru", "Mangaluru Coast NH-66", 12.9141, 74.8560, 22.0, "city", "Dakshina Kannada"),
        ("shimoga", "Shivamogga Hub", 13.9299, 75.5681, 569.0, "city", "Shivamogga"),
        ("agumbe", "Agumbe Ghat Viewpoint", 13.5030, 75.0885, 645.0, "ghat", "Shivamogga"),
        ("udupi", "Udupi / Karkala NH-66", 13.3409, 74.7421, 27.0, "city", "Udupi"),
        ("wayanad_churam", "Thamarassery / Churam View", 11.5122, 76.0205, 760.0, "ghat", "Wayanad"),
        ("kozhikode", "Kozhikode / Thamarassery Base", 11.4545, 75.9510, 85.0, "city", "Kozhikode"),
    ]

    geom_file = Path(__file__).with_name("road_geometries.json")
    geom_data: dict = {}
    if geom_file.exists():
        geom_data = json.loads(geom_file.read_text(encoding="utf-8"))

    snapped_nodes = geom_data.get("nodes", {})
    for item in nodes_data:
        node = RoadNode(*item)
        if node.id in snapped_nodes:
            node.lon, node.lat = float(snapped_nodes[node.id][0]), float(snapped_nodes[node.id][1])
        g.add_node(node)

    # Edges with realistic curved intermediate waypoints
    segments = [
        # Mumbai–Pune Expressway (fast tolled)
        ("expy_panvel_khalapur", "panvel", "khalapur", "Mumbai–Pune Expressway", "EXPRESSWAY", 100, [(18.952, 73.175), (18.902, 73.235)], 6, 0.08, 120, 0.05),
        ("expy_khalapur_khopoli", "khalapur", "khopoli_expy", "Mumbai–Pune Expressway", "EXPRESSWAY", 100, [(18.838, 73.302)], 6, 0.08, 0, 0.05),
        ("expy_khopoli_bortun", "khopoli_expy", "bor_tunnel", "Yashwantrao Chavan Expy", "EXPRESSWAY", 85, [(18.798, 73.342)], 6, 0.18, 180, 0.25),
        ("expy_bortun_lonavala", "bor_tunnel", "lonavala_expy", "Yashwantrao Chavan Expy", "EXPRESSWAY", 90, [(18.768, 73.384)], 6, 0.16, 0, 0.20),
        ("expy_lonavala_kamshet", "lonavala_expy", "kamshet", "Mumbai–Pune Expressway", "EXPRESSWAY", 100, [(18.765, 73.475)], 6, 0.07, 0, 0.05),
        ("expy_kamshet_urse", "kamshet", "urse_toll", "Mumbai–Pune Expressway", "EXPRESSWAY", 100, [(18.745, 73.598)], 6, 0.08, 140, 0.05),
        ("expy_urse_somatane", "urse_toll", "somatane", "Mumbai–Pune Expressway", "EXPRESSWAY", 100, [(18.711, 73.666)], 6, 0.05, 0, 0.05),
        ("expy_somatane_wakad", "somatane", "wakad", "Mumbai–Pune Expressway", "EXPRESSWAY", 95, [(18.651, 73.729)], 6, 0.08, 0, 0.08),
        ("wakad_shivajinagar", "wakad", "shivajinagar", "Baner–University Road", "URBAN", 55, [(18.568, 73.792), (18.545, 73.822)], 4, 0.15, 0, 0.10),

        # Old NH-48 Highway (via Khopoli town, Khandala Ghat, Lonavala market, Talegaon, Pimpri)
        ("nh48_panvel_chowk", "panvel", "chowk", "Old NH-48 Mumbai–Pune", "NH", 65, [(18.950, 73.180)], 4, 0.12, 0, 0.10),
        ("nh48_chowk_khopoli", "chowk", "khopoli_town", "Old NH-48 Highway", "NH", 60, [(18.855, 73.298), (18.818, 73.326)], 4, 0.22, 0, 0.35),
        ("nh48_khopoli_khandala", "khopoli_town", "khandala_ghat", "Khandala Bor Ghat NH-48", "GHAT", 42, [(18.778, 73.354), (18.769, 73.366), (18.761, 73.371)], 2, 0.78, 0, 0.85),
        ("nh48_khandala_lonavala", "khandala_ghat", "lonavala_town", "Khandala–Lonavala NH-48", "GHAT", 50, [(18.753, 73.390)], 4, 0.35, 0, 0.65),
        ("nh48_lonavala_karla", "lonavala_town", "karla", "Old NH-48 Highway", "NH", 65, [(18.751, 73.440)], 4, 0.14, 0, 0.20),
        ("nh48_karla_kamshet", "karla", "kamshet", "Old NH-48 Highway", "NH", 70, [(18.758, 73.515)], 4, 0.10, 0, 0.12),
        ("nh48_kamshet_talegaon", "kamshet", "talegaon", "Old NH-48 Highway", "NH", 68, [(18.749, 73.615)], 4, 0.12, 0, 0.15),
        ("nh48_talegaon_dehu", "talegaon", "dehu_road", "Old NH-48 Highway", "NH", 65, [(18.708, 73.706)], 4, 0.10, 0, 0.15),
        ("nh48_dehu_pimpri", "dehu_road", "pimpri", "Pune–Mumbai Old Hwy", "URBAN", 52, [(18.652, 73.768)], 4, 0.12, 0, 0.20),
        ("nh48_pimpri_shivaji", "pimpri", "shivajinagar", "Old Pune–Mumbai Hwy", "URBAN", 45, [(18.582, 73.825)], 4, 0.15, 0, 0.22),

        # Interchange connectors between Expy and Old NH-48
        ("link_khalapur_chowk", "chowk", "khalapur", "Khalapur Link Road", "SH", 55, [], 2, 0.15, 0, 0.08),
        ("link_khopoli_expy_town", "khopoli_expy", "khopoli_town", "Khopoli Connector", "SH", 55, [(18.805, 73.332)], 2, 0.18, 0, 0.20),
        ("link_lonavala_expy_town", "lonavala_expy", "lonavala_town", "Lonavala Exit Link", "SH", 50, [], 2, 0.20, 0, 0.18),
        ("link_lonavala_expy_karla", "lonavala_expy", "karla", "Karla Expy Ramp", "SH", 65, [], 2, 0.12, 0, 0.10),
        ("link_urse_talegaon", "urse_toll", "talegaon", "Talegaon Expy Link", "SH", 60, [], 2, 0.12, 0, 0.08),
        ("link_somatane_talegaon", "somatane", "talegaon", "Somatane–Talegaon Rd", "SH", 55, [], 2, 0.10, 0, 0.08),
        ("link_somatane_dehu", "somatane", "dehu_road", "Somatane–Dehu Link", "BYPASS", 70, [], 4, 0.08, 0, 0.10),

        # Scenic Southern Tamhini Ghat / Mulshi / Paud alternative corridor
        ("sh_khopoli_pali", "khopoli_town", "pali", "Khopoli–Pali SH-92", "SH", 58, [(18.675, 73.285)], 2, 0.30, 0, 0.30),
        ("sh_panvel_pali", "panvel", "pali", "Mumbai–Goa / Pali SH", "SH", 62, [(18.765, 73.175)], 2, 0.22, 0, 0.25),
        ("ghat_pali_tamhini", "pali", "tamhini", "Tamhini Ghat SH-78", "GHAT", 40, [(18.495, 73.325)], 2, 0.72, 0, 0.75),
        ("ghat_tamhini_mulshi", "tamhini", "mulshi", "Mulshi Valley Road", "GHAT", 48, [(18.475, 73.470)], 2, 0.50, 0, 0.45),
        ("sh_mulshi_paud", "mulshi", "paud", "Mulshi–Paud Road", "SH", 55, [(18.515, 73.562)], 2, 0.28, 0, 0.20),
        ("sh_paud_chandni", "paud", "chandni_chowk", "Paud–Pirangut–Pune Rd", "SH", 55, [(18.518, 73.695)], 2, 0.22, 0, 0.18),

        # Aamby Valley Highland Connector (Lonavala -> Mulshi)
        ("ghat_lonavala_aamby", "lonavala_town", "aamby", "Aamby Valley Ghat Rd", "GHAT", 42, [(18.680, 73.400)], 2, 0.65, 0, 0.55),
        ("ghat_aamby_mulshi", "aamby", "mulshi", "Saltar–Mulshi Ridge Rd", "GHAT", 40, [(18.555, 73.455)], 2, 0.68, 0, 0.60),

        # Northern Industrial Bypass (Talegaon -> Chakan -> Moshi -> Pune)
        ("sh_talegaon_chakan", "talegaon", "chakan", "Talegaon–Chakan MIDC Rd", "SH", 60, [(18.750, 73.770)], 4, 0.12, 0, 0.15),
        ("nh_chakan_moshi", "chakan", "moshi", "Pune–Nashik NH-60", "NH", 62, [(18.715, 73.855)], 4, 0.10, 0, 0.15),
        ("urb_moshi_pimpri", "moshi", "pimpri", "Bhosari–Pimpri Spine Rd", "URBAN", 50, [(18.652, 73.824)], 4, 0.12, 0, 0.12),
        ("urb_moshi_shivaji", "moshi", "shivajinagar", "Nashik Phata–Dapodi Hwy", "URBAN", 48, [(18.602, 73.848)], 4, 0.14, 0, 0.18),

        # Pune Western Bypass (Dehu -> Wakad -> Chandni Chowk -> Katraj) & City Core
        ("byp_dehu_wakad", "dehu_road", "wakad", "Katraj–Dehu Bypass NH-48", "BYPASS", 85, [(18.638, 73.749)], 6, 0.08, 0, 0.10),
        ("byp_wakad_chandni", "wakad", "chandni_chowk", "Katraj–Dehu Bypass NH-48", "BYPASS", 85, [(18.555, 73.768)], 6, 0.10, 0, 0.12),
        ("byp_chandni_katraj", "chandni_chowk", "katraj", "Katraj–Dehu Bypass NH-48", "BYPASS", 78, [(18.475, 73.812)], 6, 0.22, 0, 0.45),
        ("urb_chandni_shivaji", "chandni_chowk", "shivajinagar", "Paud–Kothrud–Law College Rd", "URBAN", 40, [(18.518, 73.812)], 4, 0.18, 0, 0.15),
        ("urb_shivaji_katraj", "shivajinagar", "katraj", "Satara Road (Swargate–Katraj)", "URBAN", 38, [(18.490, 73.854)], 4, 0.15, 0, 0.20),
        ("sh_shivaji_saswad", "shivajinagar", "saswad", "Dive Ghat SH-61", "GHAT", 45, [(18.452, 73.945)], 2, 0.55, 0, 0.45),
        ("sh_katraj_saswad", "katraj", "saswad", "Bopdev Ghat Rd", "GHAT", 42, [(18.398, 73.945)], 2, 0.62, 0, 0.50),

        # Southern NH-48 + Parallel Scenic / SH Routes (Pune -> Bengaluru)
        ("nh48_katraj_shirwal", "katraj", "shirwal", "NH-48 Katraj–Khed–Shirwal", "NH", 80, [(18.295, 73.920)], 4, 0.18, 85, 0.40),
        ("sh_saswad_shirwal", "saswad", "shirwal", "Saswad–Jejuri–Shirwal SH", "SH", 62, [(18.245, 74.020)], 2, 0.22, 0, 0.20),
        ("nh48_shirwal_khambatki", "shirwal", "khambatki", "Khambatki Ghat NH-48", "GHAT", 58, [(18.080, 73.984)], 4, 0.48, 0, 0.55),
        ("nh48_khambatki_satara", "khambatki", "satara", "NH-48 Satara Approach", "NH", 82, [(17.850, 74.002)], 4, 0.15, 0, 0.35),
        ("sh_shirwal_wai", "shirwal", "wai", "Wai–Pasarni SH-139", "GHAT", 50, [(18.045, 73.920)], 2, 0.42, 0, 0.35),
        ("sh_wai_satara", "wai", "satara", "Wai–Medha–Satara Rd", "SH", 58, [(17.815, 73.955)], 2, 0.28, 0, 0.22),
        ("nh48_satara_karad", "satara", "karad", "NH-48 Satara–Karad", "NH", 88, [(17.485, 74.100)], 6, 0.10, 95, 0.25),
        ("nh48_karad_kolhapur", "karad", "kolhapur", "NH-48 Karad–Kolhapur", "NH", 88, [(16.995, 74.212)], 6, 0.08, 95, 0.25),
        ("sh_karad_vita", "karad", "vita", "Karad–Vita SH-154", "SH", 62, [(17.280, 74.360)], 2, 0.15, 0, 0.12),
        ("sh_vita_sangli", "vita", "sangli", "Vita–Tasgaon–Sangli SH", "SH", 62, [(17.060, 74.558)], 2, 0.14, 0, 0.12),
        ("sh_sangli_kolhapur", "sangli", "kolhapur", "Sangli–Kolhapur Highway", "SH", 65, [(16.775, 74.412)], 4, 0.10, 0, 0.12),
        ("sh_sangli_nipani", "sangli", "nipani", "Miraj–Chikodi–Nipani SH", "SH", 60, [(16.620, 74.480)], 2, 0.16, 0, 0.15),
        ("nh48_kolhapur_nipani", "kolhapur", "nipani", "NH-48 Kolhapur–Kagal–Nipani", "NH", 88, [(16.550, 74.312)], 6, 0.10, 80, 0.25),
        ("nh48_nipani_belgaum", "nipani", "belgaum", "NH-48 Tavandi Ghat–Belgaum", "NH", 82, [(16.120, 74.440)], 6, 0.24, 0, 0.35),
        ("ghat_kolhapur_radha", "kolhapur", "radhanagari", "Radhanagari Forest SH", "GHAT", 50, [(16.560, 74.115)], 2, 0.45, 0, 0.40),
        ("ghat_radha_amboli", "radhanagari", "amboli", "Amboli–Gargoti Ghat Rd", "GHAT", 42, [(16.185, 73.998)], 2, 0.72, 0, 0.75),
        ("ghat_amboli_belgaum", "amboli", "belgaum", "Amboli–Chandgad–Belgaum", "GHAT", 50, [(15.905, 74.250)], 2, 0.48, 0, 0.55),
        ("nh48_belgaum_dharwad", "belgaum", "dharwad", "NH-48 Kittur–Dharwad", "NH", 90, [(15.655, 74.752)], 6, 0.10, 110, 0.30),
        ("sh_belgaum_saundatti", "belgaum", "saundatti", "Belgaum–Bailhongal SH", "SH", 62, [(15.805, 74.810)], 2, 0.18, 0, 0.15),
        ("sh_saundatti_hubli", "saundatti", "hubli", "Saundatti–Navalgund–Hubli", "SH", 62, [(15.565, 75.120)], 2, 0.15, 0, 0.15),
        ("nh48_dharwad_hubli", "dharwad", "hubli", "Hubli–Dharwad Bypass", "BYPASS", 85, [(15.412, 75.065)], 4, 0.10, 0, 0.35),
        ("nh48_hubli_haveri", "hubli", "haveri", "NH-48 Hubli–Haveri", "NH", 92, [(15.080, 75.264)], 6, 0.08, 100, 0.25),
        ("nh48_haveri_davangere", "haveri", "davangere", "NH-48 Haveri–Ranebennur–Davangere", "NH", 92, [(14.630, 75.662)], 6, 0.08, 95, 0.20),
        ("nh48_davangere_chitradurga", "davangere", "chitradurga", "NH-48 Davangere–Chitradurga", "NH", 92, [(14.345, 76.160)], 6, 0.12, 95, 0.30),
        ("nh48_chitradurga_hiriyur", "chitradurga", "hiriyur", "NH-48 Chitradurga–Hiriyur", "NH", 90, [(14.085, 76.508)], 6, 0.10, 0, 0.25),
        ("nh48_hiriyur_tumkur", "hiriyur", "tumkur", "NH-48 Sira–Tumkur", "NH", 90, [(13.642, 76.858)], 6, 0.08, 105, 0.25),
        ("sh_davangere_hiriyur", "davangere", "hiriyur", "Hosadurga–Hiriyur SH", "SH", 64, [(14.120, 76.265)], 2, 0.18, 0, 0.15),
        ("nh48_tumkur_nela", "tumkur", "nelamangala", "NH-48 Tumkur–Nelamangala", "NH", 85, [(13.220, 77.248)], 6, 0.08, 85, 0.35),
        ("nh48_nela_nice", "nelamangala", "nice_tumakuru", "NH-48 Tumakuru NICE Approach", "EXPRESSWAY", 80, [], 6, 0.10, 75, 0.55),
        ("nh48_nice_blr", "nice_tumakuru", "bengaluru", "Tumakuru Road Elevated Hwy", "NH", 65, [(13.020, 77.530)], 6, 0.14, 0, 0.45),
        ("nice_tum_kengeri", "nice_tumakuru", "kengeri_toll", "NICE Peripheral Ring Road", "EXPRESSWAY", 95, [(12.980, 77.465)], 6, 0.10, 120, 0.50),
        ("expy_blr_kengeri", "bengaluru", "kengeri_toll", "Mysore Road Expressway", "NH", 68, [(12.935, 77.530)], 6, 0.14, 95, 0.55),
        ("expy_blr_ecity", "bengaluru", "electronic_city", "Bangalore Elevated Tollway", "EXPRESSWAY", 75, [(12.915, 77.625)], 4, 0.12, 65, 0.60),
        ("nice_kengeri_ecity", "kengeri_toll", "electronic_city", "NICE South Corridor", "EXPRESSWAY", 95, [(12.855, 77.565)], 6, 0.10, 140, 0.45),
        ("expy_kengeri_mysuru", "kengeri_toll", "mysuru", "Bengaluru–Mysuru Expy NH-275", "EXPRESSWAY", 100, [(12.600, 77.080)], 6, 0.08, 165, 0.35),
        ("nh75_nela_hassan", "nelamangala", "hassan", "NH-75 Kunigal–Hassan Expy", "NH", 90, [(13.025, 76.750)], 4, 0.10, 110, 0.25),
        ("nh73_hassan_charmadi", "hassan", "charmadi", "Belur–Mudigere–Charmadi NH-73", "GHAT", 48, [(13.110, 75.640)], 2, 0.55, 0, 0.70),
        ("ghat_charmadi_mangaluru", "charmadi", "mangaluru", "Charmadi Ghat–Belthangady", "GHAT", 42, [(12.985, 75.260)], 2, 0.80, 0, 0.85),
        ("nh66_udupi_mangaluru", "udupi", "mangaluru", "NH-66 Coastal Highway", "NH", 72, [(13.120, 74.790)], 4, 0.10, 50, 0.25),
        ("nh206_davangere_shimoga", "davangere", "shimoga", "Channagiri–Shivamogga SH", "SH", 65, [(14.180, 75.760)], 2, 0.18, 0, 0.20),
        ("ghat_shimoga_agumbe", "shimoga", "agumbe", "Thirthahalli–Agumbe NH-169A", "GHAT", 48, [(13.690, 75.250)], 2, 0.55, 0, 0.70),
        ("ghat_agumbe_udupi", "agumbe", "udupi", "Agumbe Sunset Hairpins–Hebri", "GHAT", 38, [(13.430, 74.930)], 2, 0.88, 0, 0.90),
        ("nh766_mysuru_wayanad", "mysuru", "wayanad_churam", "NH-766 Gundlupet–Sulthan Bathery–Lakkidi", "NH", 62, [(11.680, 76.260)], 2, 0.30, 0, 0.45),
        ("ghat_churam_kozhikode", "wayanad_churam", "kozhikode", "Thamarassery Churam 9 Hairpins", "GHAT", 34, [(11.5015, 76.0085)], 2, 0.92, 0, 0.92),
    ]

    edge_geoms = geom_data.get("edges", {})
    for seg in segments:
        seg_id = seg[0]
        g.add_bidirectional_segment(*seg, precomputed_geom=edge_geoms.get(f"{seg_id}_fwd"))

    return g
