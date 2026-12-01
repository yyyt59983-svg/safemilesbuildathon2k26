"""Group 1: Core Shortest-Path & Search Algorithms.

Implements:
- Dijkstra's Algorithm
- A* (A-Star) Search
- Bidirectional Search (Bidirectional Dijkstra & Bidirectional A* with consistent potentials)
- Bellman-Ford (supports negative weights e.g. EV regenerative downhill energy)
- Floyd-Warshall (All-Pairs Shortest Path)
- Johnson's Algorithm (Sparse APSP via super-source Bellman-Ford reweighting + V x Dijkstra)
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass

from app.geo import haversine_m
from app.routing.graph import RoadGraph, RouteResult


def _reconstruct_from_prev(
    graph: RoadGraph,
    src: str,
    dst: str,
    prev_node: dict[str, str],
    prev_edge: dict[str, str],
) -> tuple[list[str], list[str]]:
    if src == dst:
        return [src], []
    if dst not in prev_node:
        return [], []
    nodes: list[str] = [dst]
    edges: list[str] = []
    cur = dst
    while cur != src:
        edges.append(prev_edge[cur])
        cur = prev_node[cur]
        nodes.append(cur)
    nodes.reverse()
    edges.reverse()
    return nodes, edges


def _heuristic(graph: RoadGraph, u: str, v: str, weight_mode: str = "time") -> float:
    nu = graph.nodes[u]
    nv = graph.nodes[v]
    d = haversine_m(nu.lat, nu.lon, nv.lat, nv.lon)
    if weight_mode == "distance":
        return d
    return d / graph.max_speed_mps


def dijkstra(
    graph: RoadGraph,
    src: str,
    dst: str,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
    avoid_hazards: bool = False,
) -> RouteResult:
    t0 = time.perf_counter()
    dist: dict[str, float] = {src: 0.0}
    prev_node: dict[str, str] = {}
    prev_edge: dict[str, str] = {}
    pq: list[tuple[float, str]] = [(0.0, src)]
    visited: set[str] = set()
    relaxations = 0

    while pq:
        d, u = heapq.heappop(pq)
        if u in visited:
            continue
        visited.add(u)
        if u == dst:
            break
        for edge in graph.adj.get(u, ()):
            w = graph.edge_cost(edge, weight_mode, traffic_mults, closed_edges, avoid_hazards)
            if math.isinf(w):
                continue
            nd = d + w
            relaxations += 1
            if nd < dist.get(edge.v, math.inf):
                dist[edge.v] = nd
                prev_node[edge.v] = u
                prev_edge[edge.v] = edge.id
                heapq.heappush(pq, (nd, edge.v))

    dt_ms = (time.perf_counter() - t0) * 1000.0
    if dst not in dist:
        return graph.make_route_result("dijkstra", [], [], math.inf, len(visited), relaxations, dt_ms)
    nodes, edges = _reconstruct_from_prev(graph, src, dst, prev_node, prev_edge)
    return graph.make_route_result(
        "dijkstra",
        nodes,
        edges,
        dist[dst],
        explored_nodes=len(visited),
        relaxations=relaxations,
        query_time_ms=dt_ms,
        traffic_mults=traffic_mults,
    )


def astar(
    graph: RoadGraph,
    src: str,
    dst: str,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
    avoid_hazards: bool = False,
) -> RouteResult:
    t0 = time.perf_counter()
    g_score: dict[str, float] = {src: 0.0}
    prev_node: dict[str, str] = {}
    prev_edge: dict[str, str] = {}
    h0 = _heuristic(graph, src, dst, weight_mode)
    pq: list[tuple[float, float, str]] = [(h0, 0.0, src)]
    closed: set[str] = set()
    relaxations = 0

    while pq:
        _, g_u, u = heapq.heappop(pq)
        if u in closed:
            continue
        closed.add(u)
        if u == dst:
            break
        for edge in graph.adj.get(u, ()):
            w = graph.edge_cost(edge, weight_mode, traffic_mults, closed_edges, avoid_hazards)
            if math.isinf(w):
                continue
            ng = g_u + w
            relaxations += 1
            if ng < g_score.get(edge.v, math.inf):
                g_score[edge.v] = ng
                prev_node[edge.v] = u
                prev_edge[edge.v] = edge.id
                f = ng + _heuristic(graph, edge.v, dst, weight_mode)
                heapq.heappush(pq, (f, ng, edge.v))

    dt_ms = (time.perf_counter() - t0) * 1000.0
    if dst not in g_score:
        return graph.make_route_result("astar", [], [], math.inf, len(closed), relaxations, dt_ms)
    nodes, edges = _reconstruct_from_prev(graph, src, dst, prev_node, prev_edge)
    return graph.make_route_result(
        "astar",
        nodes,
        edges,
        g_score[dst],
        explored_nodes=len(closed),
        relaxations=relaxations,
        query_time_ms=dt_ms,
        traffic_mults=traffic_mults,
    )


def bidirectional_dijkstra(
    graph: RoadGraph,
    src: str,
    dst: str,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
    avoid_hazards: bool = False,
) -> RouteResult:
    t0 = time.perf_counter()
    if src == dst:
        return graph.make_route_result("bidirectional_dijkstra", [src], [], 0.0, 1, 0, 0.0)

    df: dict[str, float] = {src: 0.0}
    db: dict[str, float] = {dst: 0.0}
    pf_node: dict[str, str] = {}
    pf_edge: dict[str, str] = {}
    pb_node: dict[str, str] = {}
    pb_edge: dict[str, str] = {}

    pq_f: list[tuple[float, str]] = [(0.0, src)]
    pq_b: list[tuple[float, str]] = [(0.0, dst)]
    vis_f: set[str] = set()
    vis_b: set[str] = set()

    mu = math.inf
    meet: str | None = None
    relaxations = 0

    while pq_f and pq_b:
        if pq_f[0][0] + pq_b[0][0] >= mu:
            break

        if pq_f[0][0] <= pq_b[0][0]:
            du, u = heapq.heappop(pq_f)
            if u in vis_f:
                continue
            vis_f.add(u)
            if u in db and du + db[u] < mu:
                mu = du + db[u]
                meet = u
            for edge in graph.adj.get(u, ()):
                w = graph.edge_cost(edge, weight_mode, traffic_mults, closed_edges, avoid_hazards)
                if math.isinf(w):
                    continue
                nd = du + w
                relaxations += 1
                if nd < df.get(edge.v, math.inf):
                    df[edge.v] = nd
                    pf_node[edge.v] = u
                    pf_edge[edge.v] = edge.id
                    heapq.heappush(pq_f, (nd, edge.v))
                    if edge.v in db and nd + db[edge.v] < mu:
                        mu = nd + db[edge.v]
                        meet = edge.v
        else:
            dv, v = heapq.heappop(pq_b)
            if v in vis_b:
                continue
            vis_b.add(v)
            if v in df and df[v] + dv < mu:
                mu = df[v] + dv
                meet = v
            for edge in graph.radj.get(v, ()):
                w = graph.edge_cost(edge, weight_mode, traffic_mults, closed_edges, avoid_hazards)
                if math.isinf(w):
                    continue
                nd = dv + w
                relaxations += 1
                if nd < db.get(edge.u, math.inf):
                    db[edge.u] = nd
                    pb_node[edge.u] = v
                    pb_edge[edge.u] = edge.id
                    heapq.heappush(pq_b, (nd, edge.u))
                    if edge.u in df and df[edge.u] + nd < mu:
                        mu = df[edge.u] + nd
                        meet = edge.u

    dt_ms = (time.perf_counter() - t0) * 1000.0
    explored = len(vis_f | vis_b)
    if meet is None or math.isinf(mu):
        return graph.make_route_result("bidirectional_dijkstra", [], [], math.inf, explored, relaxations, dt_ms)

    f_nodes, f_edges = _reconstruct_from_prev(graph, src, meet, pf_node, pf_edge)
    b_nodes: list[str] = []
    b_edges: list[str] = []
    cur = meet
    while cur != dst:
        b_edges.append(pb_edge[cur])
        cur = pb_node[cur]
        b_nodes.append(cur)

    return graph.make_route_result(
        "bidirectional_dijkstra",
        f_nodes + b_nodes,
        f_edges + b_edges,
        mu,
        explored_nodes=explored,
        relaxations=relaxations,
        query_time_ms=dt_ms,
        traffic_mults=traffic_mults,
        metadata={"meeting_node": meet, "forward_explored": len(vis_f), "backward_explored": len(vis_b)},
    )


def bidirectional_astar(
    graph: RoadGraph,
    src: str,
    dst: str,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
    avoid_hazards: bool = False,
) -> RouteResult:
    """Symmetric consistent-potential Bidirectional A* (Ikeda et al. / Goldberg & Harrelson)."""
    t0 = time.perf_counter()
    if src == dst:
        return graph.make_route_result("bidirectional_astar", [src], [], 0.0, 1, 0, 0.0)

    def pi_f(u: str) -> float:
        return 0.5 * (_heuristic(graph, u, dst, weight_mode) - _heuristic(graph, src, u, weight_mode))

    def pi_b(u: str) -> float:
        return -pi_f(u)

    df: dict[str, float] = {src: 0.0}
    db: dict[str, float] = {dst: 0.0}
    pf_node: dict[str, str] = {}
    pf_edge: dict[str, str] = {}
    pb_node: dict[str, str] = {}
    pb_edge: dict[str, str] = {}

    pq_f: list[tuple[float, str]] = [(pi_f(src), src)]
    pq_b: list[tuple[float, str]] = [(pi_b(dst), dst)]
    vis_f: set[str] = set()
    vis_b: set[str] = set()

    mu = math.inf
    meet: str | None = None
    relaxations = 0
    pot_offset = pi_f(dst) - pi_f(src)  # constant potential shift: d(s,t) = d_pi_f(s,t) - (pi_f(t) - pi_f(s))

    while pq_f and pq_b:
        top_f = pq_f[0][0]
        top_b = pq_b[0][0]
        # Consistent potential stopping bound: reduced path lengths sum >= mu + pi_f(dst) - pi_f(src)
        if top_f + top_b >= mu + pi_f(dst) + pi_b(src):
            break

        if top_f <= top_b:
            _, u = heapq.heappop(pq_f)
            if u in vis_f:
                continue
            vis_f.add(u)
            du = df[u]
            if u in db and du + db[u] < mu:
                mu = du + db[u]
                meet = u
            for edge in graph.adj.get(u, ()):
                w = graph.edge_cost(edge, weight_mode, traffic_mults, closed_edges, avoid_hazards)
                if math.isinf(w):
                    continue
                nd = du + w
                relaxations += 1
                if nd < df.get(edge.v, math.inf):
                    df[edge.v] = nd
                    pf_node[edge.v] = u
                    pf_edge[edge.v] = edge.id
                    heapq.heappush(pq_f, (nd + pi_f(edge.v), edge.v))
                    if edge.v in db and nd + db[edge.v] < mu:
                        mu = nd + db[edge.v]
                        meet = edge.v
        else:
            _, v = heapq.heappop(pq_b)
            if v in vis_b:
                continue
            vis_b.add(v)
            dv = db[v]
            if v in df and df[v] + dv < mu:
                mu = df[v] + dv
                meet = v
            for edge in graph.radj.get(v, ()):
                w = graph.edge_cost(edge, weight_mode, traffic_mults, closed_edges, avoid_hazards)
                if math.isinf(w):
                    continue
                nd = dv + w
                relaxations += 1
                if nd < db.get(edge.u, math.inf):
                    db[edge.u] = nd
                    pb_node[edge.u] = v
                    pb_edge[edge.u] = edge.id
                    heapq.heappush(pq_b, (nd + pi_b(edge.u), edge.u))
                    if edge.u in df and df[edge.u] + nd < mu:
                        mu = df[edge.u] + nd
                        meet = edge.u

    dt_ms = (time.perf_counter() - t0) * 1000.0
    explored = len(vis_f | vis_b)
    if meet is None or math.isinf(mu):
        return graph.make_route_result("bidirectional_astar", [], [], math.inf, explored, relaxations, dt_ms)

    f_nodes, f_edges = _reconstruct_from_prev(graph, src, meet, pf_node, pf_edge)
    b_nodes: list[str] = []
    b_edges: list[str] = []
    cur = meet
    while cur != dst:
        b_edges.append(pb_edge[cur])
        cur = pb_node[cur]
        b_nodes.append(cur)

    return graph.make_route_result(
        "bidirectional_astar",
        f_nodes + b_nodes,
        f_edges + b_edges,
        mu,
        explored_nodes=explored,
        relaxations=relaxations,
        query_time_ms=dt_ms,
        traffic_mults=traffic_mults,
        metadata={
            "meeting_node": meet,
            "forward_explored": len(vis_f),
            "backward_explored": len(vis_b),
            "potential_shift": round(pot_offset, 3),
        },
    )


def bellman_ford(
    graph: RoadGraph,
    src: str,
    dst: str,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
    avoid_hazards: bool = False,
) -> RouteResult:
    """Bellman-Ford shortest path supporting negative edge weights (e.g. weight_mode='ev_energy')."""
    t0 = time.perf_counter()
    nodes = graph.node_ids()
    dist: dict[str, float] = {n: math.inf for n in nodes}
    dist[src] = 0.0
    prev_node: dict[str, str] = {}
    prev_edge: dict[str, str] = {}
    relaxations = 0
    edge_items = [
        (e, graph.edge_cost(e, weight_mode, traffic_mults, closed_edges, avoid_hazards))
        for e in graph.edges.values()
    ]
    edge_items = [(e, w) for e, w in edge_items if not math.isinf(w)]

    iterations = 0
    for _ in range(len(nodes) - 1):
        iterations += 1
        updated = False
        for e, w in edge_items:
            relaxations += 1
            du = dist[e.u]
            if du != math.inf and du + w < dist[e.v] - 1e-12:
                dist[e.v] = du + w
                prev_node[e.v] = e.u
                prev_edge[e.v] = e.id
                updated = True
        if not updated:
            break

    has_negative_cycle = False
    for e, w in edge_items:
        du = dist[e.u]
        if du != math.inf and du + w < dist[e.v] - 1e-9:
            has_negative_cycle = True
            break

    dt_ms = (time.perf_counter() - t0) * 1000.0
    if has_negative_cycle or math.isinf(dist.get(dst, math.inf)):
        return graph.make_route_result(
            "bellman_ford",
            [],
            [],
            math.inf,
            explored_nodes=len(nodes),
            relaxations=relaxations,
            query_time_ms=dt_ms,
            metadata={"negative_cycle": has_negative_cycle, "iterations": iterations},
        )

    path_nodes, path_edges = _reconstruct_from_prev(graph, src, dst, prev_node, prev_edge)
    return graph.make_route_result(
        "bellman_ford",
        path_nodes,
        path_edges,
        dist[dst],
        explored_nodes=len(nodes),
        relaxations=relaxations,
        query_time_ms=dt_ms,
        traffic_mults=traffic_mults,
        metadata={"negative_cycle": False, "iterations": iterations, "weight_mode": weight_mode},
    )


@dataclass
class APSPTable:
    algorithm: str
    node_order: list[str]
    idx_map: dict[str, int]
    dist: list[list[float]]
    next_hop: list[list[int]]
    next_edge: list[list[str | None]]
    preprocessing_time_ms: float
    metadata: dict


def build_floyd_warshall_table(
    graph: RoadGraph,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
    avoid_hazards: bool = False,
) -> APSPTable:
    t0 = time.perf_counter()
    nodes = graph.node_ids()
    n = len(nodes)
    idx = {nid: i for i, nid in enumerate(nodes)}
    dist = [[math.inf] * n for _ in range(n)]
    next_hop = [[-1] * n for _ in range(n)]
    next_edge: list[list[str | None]] = [[None] * n for _ in range(n)]

    for i in range(n):
        dist[i][i] = 0.0
        next_hop[i][i] = i

    for e in graph.edges.values():
        w = graph.edge_cost(e, weight_mode, traffic_mults, closed_edges, avoid_hazards)
        if math.isinf(w):
            continue
        iu, iv = idx[e.u], idx[e.v]
        if w < dist[iu][iv]:
            dist[iu][iv] = w
            next_hop[iu][iv] = iv
            next_edge[iu][iv] = e.id

    for k in range(n):
        dk = dist[k]
        for i in range(n):
            dik = dist[i][k]
            if dik == math.inf:
                continue
            di = dist[i]
            nhi = next_hop[i]
            nei = next_edge[i]
            for j in range(n):
                cand = dik + dk[j]
                if cand < di[j]:
                    di[j] = cand
                    nhi[j] = nhi[k]
                    nei[j] = nei[k]

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return APSPTable(
        algorithm="floyd_warshall",
        node_order=nodes,
        idx_map=idx,
        dist=dist,
        next_hop=next_hop,
        next_edge=next_edge,
        preprocessing_time_ms=round(dt_ms, 4),
        metadata={"vertices": n, "complexity": "O(V^3)"},
    )


def build_johnsons_table(
    graph: RoadGraph,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
    avoid_hazards: bool = False,
) -> APSPTable:
    """Johnson's Algorithm: Bellman-Ford super-source potentials + V runs of Dijkstra."""
    t0 = time.perf_counter()
    nodes = graph.node_ids()
    n = len(nodes)
    idx = {nid: i for i, nid in enumerate(nodes)}

    # Step 1: Virtual super-source q -> all v with weight 0; run Bellman-Ford
    h: dict[str, float] = {nid: 0.0 for nid in nodes}
    edge_costs = [
        (e, graph.edge_cost(e, weight_mode, traffic_mults, closed_edges, avoid_hazards))
        for e in graph.edges.values()
    ]
    edge_costs = [(e, w) for e, w in edge_costs if not math.isinf(w)]

    for _ in range(n):
        changed = False
        for e, w in edge_costs:
            if h[e.u] + w < h[e.v] - 1e-12:
                h[e.v] = h[e.u] + w
                changed = True
        if not changed:
            break

    # Step 2: Reweight w'(u, v) = w(u, v) + h[u] - h[v] >= 0
    reweighted_adj: dict[str, list[tuple[str, str, float]]] = {nid: [] for nid in nodes}
    for e, w in edge_costs:
        rw = max(0.0, w + h[e.u] - h[e.v])
        reweighted_adj[e.u].append((e.v, e.id, rw))

    # Step 3: Run Dijkstra from every vertex and recover true distances
    dist = [[math.inf] * n for _ in range(n)]
    next_hop = [[-1] * n for _ in range(n)]
    next_edge: list[list[str | None]] = [[None] * n for _ in range(n)]

    for s_id in nodes:
        si = idx[s_id]
        d_rw: dict[str, float] = {s_id: 0.0}
        first_hop: dict[str, int] = {s_id: si}
        first_edge: dict[str, str | None] = {s_id: None}
        pq: list[tuple[float, str]] = [(0.0, s_id)]
        vis: set[str] = set()
        while pq:
            du, u = heapq.heappop(pq)
            if u in vis:
                continue
            vis.add(u)
            ui = idx[u]
            dist[si][ui] = du - h[s_id] + h[u]
            next_hop[si][ui] = first_hop[u]
            next_edge[si][ui] = first_edge[u]
            for v, eid, rw in reweighted_adj[u]:
                nd = du + rw
                if nd < d_rw.get(v, math.inf):
                    d_rw[v] = nd
                    if u == s_id:
                        first_hop[v] = idx[v]
                        first_edge[v] = eid
                    else:
                        first_hop[v] = first_hop[u]
                        first_edge[v] = first_edge[u]
                    heapq.heappush(pq, (nd, v))

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return APSPTable(
        algorithm="johnsons",
        node_order=nodes,
        idx_map=idx,
        dist=dist,
        next_hop=next_hop,
        next_edge=next_edge,
        preprocessing_time_ms=round(dt_ms, 4),
        metadata={"vertices": n, "potentials_min": round(min(h.values()), 3), "potentials_max": round(max(h.values()), 3)},
    )


def query_apsp_table(
    graph: RoadGraph,
    table: APSPTable,
    src: str,
    dst: str,
    traffic_mults: dict[str, float] | None = None,
) -> RouteResult:
    t0 = time.perf_counter()
    si = table.idx_map[src]
    di = table.idx_map[dst]
    cost = table.dist[si][di]
    if math.isinf(cost):
        return graph.make_route_result(table.algorithm, [], [], math.inf, 0, 0, 0.0, table.preprocessing_time_ms)

    nodes = [src]
    edges: list[str] = []
    cur = si
    guard = 0
    while cur != di and guard < len(table.node_order) + 2:
        guard += 1
        nxt = table.next_hop[cur][di]
        eid = table.next_edge[cur][di]
        if nxt < 0 or eid is None:
            break
        edges.append(eid)
        nodes.append(table.node_order[nxt])
        cur = nxt

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return graph.make_route_result(
        table.algorithm,
        nodes,
        edges,
        cost,
        explored_nodes=len(nodes),
        relaxations=0,
        query_time_ms=dt_ms,
        preprocessing_time_ms=table.preprocessing_time_ms,
        traffic_mults=traffic_mults,
        metadata=table.metadata,
    )
