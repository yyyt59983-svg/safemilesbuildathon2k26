"""Group 3: Alternative & Multi-Path Algorithms.

Implements:
- Yen's Algorithm (exact top-k loopless shortest paths)
- Penalty / Edge-Weight Perturbation
- Plateau / Via-Node Routing (Abraham et al. / Bader et al. via-route diversity)
- All Possible Simple Paths (bounded branch-and-bound + multi-algorithm fusion)
"""

from __future__ import annotations

import heapq
import math
import time

from app.routing.graph import RoadGraph, RouteResult


def _constrained_dijkstra(
    graph: RoadGraph,
    src: str,
    dst: str,
    banned_nodes: set[str],
    banned_edges: set[str],
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
) -> tuple[list[str], list[str], float, int]:
    if src in banned_nodes or dst in banned_nodes:
        return [], [], math.inf, 0
    dist: dict[str, float] = {src: 0.0}
    prev_node: dict[str, str] = {}
    prev_edge: dict[str, str] = {}
    pq: list[tuple[float, str]] = [(0.0, src)]
    vis: set[str] = set()
    while pq:
        du, u = heapq.heappop(pq)
        if u in vis:
            continue
        vis.add(u)
        if u == dst:
            break
        for e in graph.adj.get(u, ()):
            if e.id in banned_edges or e.v in banned_nodes:
                continue
            w = graph.edge_cost(e, weight_mode, traffic_mults, closed_edges)
            if math.isinf(w):
                continue
            nd = du + w
            if nd < dist.get(e.v, math.inf):
                dist[e.v] = nd
                prev_node[e.v] = u
                prev_edge[e.v] = e.id
                heapq.heappush(pq, (nd, e.v))

    if dst not in dist:
        return [], [], math.inf, len(vis)

    nodes = [dst]
    edges: list[str] = []
    cur = dst
    while cur != src:
        edges.append(prev_edge[cur])
        cur = prev_node[cur]
        nodes.append(cur)
    nodes.reverse()
    edges.reverse()
    return nodes, edges, dist[dst], len(vis)


def _jaccard_overlap(edges_a: list[str], edges_b: list[str], graph: RoadGraph) -> float:
    sa, sb = set(edges_a), set(edges_b)
    inter = sum(graph.edges[e].length_m for e in (sa & sb))
    union = sum(graph.edges[e].length_m for e in (sa | sb))
    return (inter / union) if union > 0 else 0.0


def _route_label(graph: RoadGraph, node_path: list[str], edge_ids: list[str]) -> str:
    if not edge_ids:
        return "Direct"
    classes = [graph.edges[eid].road_class for eid in edge_ids]
    ghats = [graph.nodes[nid].name.split()[0] for nid in node_path[1:-1] if graph.nodes[nid].node_type in ("ghat", "hub", "city")]
    primary_via = ghats[len(ghats) // 2] if ghats else (graph.nodes[node_path[len(node_path) // 2]].name if len(node_path) > 2 else graph.edges[edge_ids[0]].name)
    if all(c in ("EXPRESSWAY", "URBAN", "BYPASS") for c in classes):
        tag = "Expressway"
    elif "GHAT" in classes:
        tag = "Ghat Route"
    elif "SH" in classes:
        tag = "State Hwy"
    else:
        tag = "NH-48"
    return f"{tag} via {primary_via}"


def yens_k_shortest(
    graph: RoadGraph,
    src: str,
    dst: str,
    k: int = 8,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
) -> list[RouteResult]:
    """Yen's Algorithm: exact top-k simple (loopless) paths in cost order."""
    t0 = time.perf_counter()
    n0, e0, c0, exp0 = _constrained_dijkstra(graph, src, dst, set(), set(), weight_mode, traffic_mults, closed_edges)
    if not n0:
        return []

    A: list[tuple[list[str], list[str], float]] = [(n0, e0, c0)]
    B: list[tuple[float, list[str], list[str]]] = []
    seen_paths: set[tuple[str, ...]] = {tuple(e0)}
    total_explored = exp0

    for _ in range(1, k):
        prev_nodes, prev_edges, _ = A[-1]
        for i in range(len(prev_nodes) - 1):
            spur_node = prev_nodes[i]
            root_nodes = prev_nodes[: i + 1]
            root_edges = prev_edges[:i]
            root_cost = sum(graph.edge_cost(graph.edges[eid], weight_mode, traffic_mults, closed_edges) for eid in root_edges)

            banned_edges: set[str] = set()
            for p_nodes, p_edges, _ in A:
                if len(p_edges) > i and p_nodes[: i + 1] == root_nodes:
                    banned_edges.add(p_edges[i])

            banned_nodes = set(root_nodes[:-1])
            s_nodes, s_edges, s_cost, exp_s = _constrained_dijkstra(
                graph, spur_node, dst, banned_nodes, banned_edges, weight_mode, traffic_mults, closed_edges
            )
            total_explored += exp_s
            if not s_nodes:
                continue

            total_nodes = root_nodes[:-1] + s_nodes
            total_edges = root_edges + s_edges
            key = tuple(total_edges)
            if key not in seen_paths:
                seen_paths.add(key)
                heapq.heappush(B, (root_cost + s_cost, total_nodes, total_edges))

        if not B:
            break
        best_cost, best_nodes, best_edges = heapq.heappop(B)
        A.append((best_nodes, best_edges, best_cost))

    dt_ms = (time.perf_counter() - t0) * 1000.0
    base_cost = A[0][2]
    out: list[RouteResult] = []
    for idx, (nodes, edges, cost) in enumerate(A):
        overlap = _jaccard_overlap(edges, A[0][1], graph) if idx > 0 else 1.0
        out.append(
            graph.make_route_result(
                "yens_k_shortest",
                nodes,
                edges,
                cost,
                explored_nodes=total_explored,
                query_time_ms=dt_ms,
                traffic_mults=traffic_mults,
                metadata={
                    "rank": idx + 1,
                    "label": _route_label(graph, nodes, edges),
                    "stretch_ratio": round(cost / max(1e-6, base_cost), 3),
                    "overlap_with_primary": round(overlap, 3),
                },
            )
        )
    return out


def penalty_alternative_paths(
    graph: RoadGraph,
    src: str,
    dst: str,
    k: int = 5,
    penalty_factor: float = 1.65,
    max_overlap: float = 0.85,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
) -> list[RouteResult]:
    """Penalty / Edge-Weight Perturbation: iteratively inflates edge weights along discovered paths."""
    t0 = time.perf_counter()
    perturbed = dict(traffic_mults or {})
    selected: list[tuple[list[str], list[str], float]] = []
    seen: set[tuple[str, ...]] = set()
    total_explored = 0

    for attempt in range(k * 4):
        if len(selected) >= k:
            break
        nodes, edges, _, exp = _constrained_dijkstra(graph, src, dst, set(), set(), weight_mode, perturbed, closed_edges)
        total_explored += exp
        if not nodes:
            break
        true_cost = sum(graph.edge_cost(graph.edges[eid], weight_mode, traffic_mults, closed_edges) for eid in edges)
        key = tuple(edges)
        if key not in seen:
            seen.add(key)
            if not selected or max(_jaccard_overlap(edges, s_edges, graph) for _, s_edges, _ in selected) <= max_overlap:
                selected.append((nodes, edges, true_cost))
        # Perturb used edges (+ slight bleed onto reverse edge)
        for eid in edges:
            perturbed[eid] = perturbed.get(eid, 1.0) * penalty_factor
            rev_id = eid[:-4] + "_rev" if eid.endswith("_fwd") else (eid[:-4] + "_fwd" if eid.endswith("_rev") else "")
            if rev_id and rev_id in graph.edges:
                perturbed[rev_id] = perturbed.get(rev_id, 1.0) * (1.0 + (penalty_factor - 1.0) * 0.4)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    if not selected:
        return []
    selected.sort(key=lambda x: x[2])
    base_cost = selected[0][2]
    return [
        graph.make_route_result(
            "penalty_perturbation",
            nodes,
            edges,
            cost,
            explored_nodes=total_explored,
            query_time_ms=dt_ms,
            traffic_mults=traffic_mults,
            metadata={
                "rank": idx + 1,
                "label": _route_label(graph, nodes, edges),
                "penalty_factor": penalty_factor,
                "stretch_ratio": round(cost / max(1e-6, base_cost), 3),
                "overlap_with_primary": round(_jaccard_overlap(edges, selected[0][1], graph), 3) if idx > 0 else 1.0,
            },
        )
        for idx, (nodes, edges, cost) in enumerate(selected)
    ]


def plateau_via_node_paths(
    graph: RoadGraph,
    src: str,
    dst: str,
    k: int = 5,
    max_stretch: float = 1.65,
    max_overlap: float = 0.80,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
) -> list[RouteResult]:
    """
    Plateau / Via-Node Routing:
    Computes forward & backward shortest-path trees, identifies plateau segments & via-nodes
    within stretch bound, checks looplessness, and selects diverse routes.
    """
    t0 = time.perf_counter()

    def sssp(start: str, reverse: bool) -> tuple[dict[str, float], dict[str, str], dict[str, str]]:
        dist: dict[str, float] = {start: 0.0}
        p_node: dict[str, str] = {}
        p_edge: dict[str, str] = {}
        pq: list[tuple[float, str]] = [(0.0, start)]
        vis: set[str] = set()
        while pq:
            du, u = heapq.heappop(pq)
            if u in vis:
                continue
            vis.add(u)
            nbrs = graph.radj.get(u, ()) if reverse else graph.adj.get(u, ())
            for e in nbrs:
                w = graph.edge_cost(e, weight_mode, traffic_mults, closed_edges)
                if math.isinf(w):
                    continue
                nxt = e.u if reverse else e.v
                nd = du + w
                if nd < dist.get(nxt, math.inf):
                    dist[nxt] = nd
                    p_node[nxt] = u
                    p_edge[nxt] = e.id
                    heapq.heappush(pq, (nd, nxt))
        return dist, p_node, p_edge

    df, pf_node, pf_edge = sssp(src, reverse=False)
    db, pb_node, pb_edge = sssp(dst, reverse=True)

    if dst not in df:
        return []
    opt_cost = df[dst]

    # Measure plateau length (consecutive shared edges between forward and backward trees)
    plateau_len: dict[str, float] = {}
    for v in graph.nodes:
        if v not in df or v not in db:
            continue
        if df[v] + db[v] > opt_cost * max_stretch:
            continue
        plen = 0.0
        cur = v
        while cur in pf_node and cur in pb_node:
            # Check if forward predecessor equals backward node or edges align
            prev_n = pf_node[cur]
            if pb_node.get(prev_n) == cur:
                plen += graph.edges[pf_edge[cur]].length_m
                cur = prev_n
            else:
                break
        plateau_len[v] = plen

    # Build candidate via-node routes
    candidates: list[tuple[float, float, str, list[str], list[str]]] = []
    seen: set[tuple[str, ...]] = set()
    for v in graph.nodes:
        if v not in df or v not in db:
            continue
        total_cost = df[v] + db[v]
        if total_cost > opt_cost * max_stretch + 1e-6:
            continue

        # Reconstruct src -> v
        fnodes = [v]
        fedges: list[str] = []
        cur = v
        while cur != src:
            fedges.append(pf_edge[cur])
            cur = pf_node[cur]
            fnodes.append(cur)
        fnodes.reverse()
        fedges.reverse()

        # Reconstruct v -> dst
        bnodes: list[str] = []
        bedges: list[str] = []
        cur = v
        while cur != dst:
            bedges.append(pb_edge[cur])
            cur = pb_node[cur]
            bnodes.append(cur)

        full_nodes = fnodes + bnodes
        if len(set(full_nodes)) != len(full_nodes):
            continue  # Skip self-intersecting U-turn loops
        full_edges = fedges + bedges
        key = tuple(full_edges)
        if key in seen:
            continue
        seen.add(key)

        # Score: lower stretch & longer plateau preferred
        score = (total_cost / max(1e-6, opt_cost)) - 0.00001 * plateau_len.get(v, 0.0)
        candidates.append((score, total_cost, v, full_nodes, full_edges))

    candidates.sort(key=lambda x: (x[1], x[0]))
    selected: list[tuple[str, list[str], list[str], float]] = []
    for _, cost, via_v, nodes, edges in candidates:
        if len(selected) >= k:
            break
        if not selected or max(_jaccard_overlap(edges, s_edges, graph) for _, _, s_edges, _ in selected) <= max_overlap:
            selected.append((via_v, nodes, edges, cost))

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return [
        graph.make_route_result(
            "plateau_via_node",
            nodes,
            edges,
            cost,
            explored_nodes=len(df) + len(db),
            query_time_ms=dt_ms,
            traffic_mults=traffic_mults,
            metadata={
                "rank": idx + 1,
                "via_node": via_v,
                "via_name": graph.nodes[via_v].name,
                "plateau_length_m": round(plateau_len.get(via_v, 0.0), 1),
                "label": _route_label(graph, nodes, edges),
                "stretch_ratio": round(cost / max(1e-6, opt_cost), 3),
                "overlap_with_primary": round(_jaccard_overlap(edges, selected[0][2], graph), 3) if idx > 0 else 1.0,
            },
        )
        for idx, (via_v, nodes, edges, cost) in enumerate(selected)
    ]


def all_possible_paths(
    graph: RoadGraph,
    src: str,
    dst: str,
    max_paths: int = 20,
    max_stretch: float = 1.9,
    weight_mode: str = "time",
    traffic_mults: dict[str, float] | None = None,
    closed_edges: set[str] | None = None,
) -> list[RouteResult]:
    """
    Finds ALL viable simple on-road paths between src and dst within max_stretch of optimal,
    combining bounded A*-pruned DFS enumeration with Yen's, Plateau, and Penalty discovery.
    """
    t0 = time.perf_counter()
    # Reverse Dijkstra from dst to get exact remaining lower bound h_exact(u) for branch-and-bound pruning
    rem_dist: dict[str, float] = {dst: 0.0}
    pq: list[tuple[float, str]] = [(0.0, dst)]
    vis: set[str] = set()
    while pq:
        du, u = heapq.heappop(pq)
        if u in vis:
            continue
        vis.add(u)
        for e in graph.radj.get(u, ()):
            w = graph.edge_cost(e, weight_mode, traffic_mults, closed_edges)
            if math.isinf(w):
                continue
            nd = du + w
            if nd < rem_dist.get(e.u, math.inf):
                rem_dist[e.u] = nd
                heapq.heappush(pq, (nd, e.u))

    if src not in rem_dist:
        return []

    opt_cost = rem_dist[src]
    budget = max(opt_cost * max_stretch, opt_cost + 60.0)

    # Bounded simple-path DFS (capped to avoid combinatorial blowup on long continental paths)
    found_map: dict[tuple[str, ...], tuple[list[str], list[str], float, str]] = {}
    dfs_expansions = 0
    max_expansions = 4000

    def dfs(u: str, g_cost: float, path_nodes: list[str], path_edges: list[str], visited_set: set[str]) -> None:
        nonlocal dfs_expansions
        if dfs_expansions >= max_expansions or len(found_map) >= max_paths * 3:
            return
        if u == dst:
            found_map[tuple(path_edges)] = (list(path_nodes), list(path_edges), g_cost, "all_paths_dfs")
            return
        dfs_expansions += 1
        # Order neighbors by total f = g + w + rem_dist(v) so shortest routes are discovered first
        candidates = []
        for e in graph.adj.get(u, ()):
            if e.v in visited_set:
                continue
            w = graph.edge_cost(e, weight_mode, traffic_mults, closed_edges)
            if math.isinf(w) or e.v not in rem_dist:
                continue
            lb = g_cost + w + rem_dist[e.v]
            if lb <= budget + 1e-6:
                candidates.append((lb, w, e))
        candidates.sort(key=lambda item: item[0])

        for _, w, e in candidates:
            visited_set.add(e.v)
            path_nodes.append(e.v)
            path_edges.append(e.id)
            dfs(e.v, g_cost + w, path_nodes, path_edges, visited_set)
            path_edges.pop()
            path_nodes.pop()
            visited_set.remove(e.v)

    dfs(src, 0.0, [src], [], {src})

    # Merge Yen's + Plateau + Penalty to guarantee diversity & top-k exactness even on long corridors
    for r in yens_k_shortest(graph, src, dst, k=min(12, max_paths), weight_mode=weight_mode, traffic_mults=traffic_mults, closed_edges=closed_edges):
        found_map.setdefault(tuple(r.edge_ids), (r.node_path, r.edge_ids, r.cost, "yens_k_shortest"))
    for r in plateau_via_node_paths(graph, src, dst, k=6, max_stretch=max_stretch, max_overlap=0.92, weight_mode=weight_mode, traffic_mults=traffic_mults, closed_edges=closed_edges):
        found_map.setdefault(tuple(r.edge_ids), (r.node_path, r.edge_ids, r.cost, "plateau_via_node"))
    for r in penalty_alternative_paths(graph, src, dst, k=6, max_overlap=0.92, weight_mode=weight_mode, traffic_mults=traffic_mults, closed_edges=closed_edges):
        found_map.setdefault(tuple(r.edge_ids), (r.node_path, r.edge_ids, r.cost, "penalty_perturbation"))

    ordered = sorted(found_map.values(), key=lambda x: x[2])[:max_paths]
    dt_ms = (time.perf_counter() - t0) * 1000.0
    primary_edges = ordered[0][1]

    results: list[RouteResult] = []
    for idx, (nodes, edges, cost, source_alg) in enumerate(ordered):
        toll = sum(graph.edges[eid].toll_cost for eid in edges)
        avg_hazard = sum(graph.edges[eid].hazard_risk * graph.edges[eid].length_m for eid in edges) / max(
            1.0, sum(graph.edges[eid].length_m for eid in edges)
        )
        road_classes = sorted({graph.edges[eid].road_class for eid in edges})
        results.append(
            graph.make_route_result(
                "all_possible_paths",
                nodes,
                edges,
                cost,
                explored_nodes=dfs_expansions + len(vis),
                query_time_ms=dt_ms,
                traffic_mults=traffic_mults,
                metadata={
                    "rank": idx + 1,
                    "discovered_by": source_alg,
                    "label": _route_label(graph, nodes, edges),
                    "stretch_ratio": round(cost / max(1e-6, opt_cost), 3),
                    "overlap_with_primary": round(_jaccard_overlap(edges, primary_edges, graph), 3) if idx > 0 else 1.0,
                    "toll_cost": round(toll, 0),
                    "hazard_score": round(avg_hazard, 3),
                    "road_classes": road_classes,
                },
            )
        )
    return results
