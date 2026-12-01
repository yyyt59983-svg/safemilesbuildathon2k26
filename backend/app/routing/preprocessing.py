"""Group 2: Speed-Up & Graph Preprocessing Frameworks.

Implements:
- Contraction Hierarchies (CH) with witness search & shortcut unpacking
- Customizable Contraction Hierarchies (CCH) with metric-independent chordal topology + fast triangle customization
- Customizable Route Planning (CRP / Multi-Level Dijkstra) with recursive cell partitioning + boundary overlay
- ALT (A*, Landmarks, and Triangle Inequality)
- Hub Labeling (2-Hop Pruned Landmark Labeling)
- Transit Node Routing (TNR) with access nodes, distance table & exact locality filter
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field

from app.routing.core_search import bidirectional_dijkstra, dijkstra
from app.routing.graph import RoadGraph, RouteResult


# ---------------------------------------------------------------------------
# 1. Contraction Hierarchies (CH)
# ---------------------------------------------------------------------------

@dataclass
class _CHEdge:
    to: str
    cost: float
    is_shortcut: bool
    edge_id: str | None = None
    mid: str | None = None
    left: _CHEdge | None = None
    right: _CHEdge | None = None


class ContractionHierarchies:
    """Standard Contraction Hierarchies (Geisberger et al., 2008)."""

    def __init__(self, graph: RoadGraph) -> None:
        self.graph = graph
        self.rank: dict[str, int] = {}
        self.up_adj: dict[str, list[_CHEdge]] = {n: [] for n in graph.nodes}
        self.down_adj: dict[str, list[_CHEdge]] = {n: [] for n in graph.nodes}  # stored at target v for incoming u->v (rank[u] > rank[v])
        self.preprocessing_time_ms: float = 0.0
        self.shortcut_count: int = 0
        self._build()

    def _build(self) -> None:
        t0 = time.perf_counter()
        nodes = list(self.graph.nodes.keys())
        # Working adjacency: u -> {v: _CHEdge}
        work_out: dict[str, dict[str, _CHEdge]] = {n: {} for n in nodes}
        work_in: dict[str, dict[str, _CHEdge]] = {n: {} for n in nodes}

        for e in self.graph.edges.values():
            w = e.base_time_s
            cur = work_out[e.u].get(e.v)
            if cur is None or w < cur.cost:
                ce = _CHEdge(to=e.v, cost=w, is_shortcut=False, edge_id=e.id)
                work_out[e.u][e.v] = ce
                work_in[e.v][e.u] = _CHEdge(to=e.u, cost=w, is_shortcut=False, edge_id=e.id)

        contracted: set[str] = set()
        contracted_neighbors: dict[str, int] = {n: 0 for n in nodes}
        level: dict[str, int] = {n: 0 for n in nodes}

        def witness_exists(u: str, w: str, via_v: str, max_cost: float) -> bool:
            dist: dict[str, float] = {u: 0.0}
            pq: list[tuple[float, int, str]] = [(0.0, 0, u)]
            settled = 0
            while pq and settled < 60:
                d, hops, x = heapq.heappop(pq)
                if d > max_cost + 1e-9:
                    return False
                if x == w:
                    return True
                if d > dist.get(x, math.inf):
                    continue
                settled += 1
                if hops >= 5:
                    continue
                for y, ce in work_out[x].items():
                    if y in contracted or y == via_v:
                        continue
                    nd = d + ce.cost
                    if nd <= max_cost + 1e-9 and nd < dist.get(y, math.inf):
                        dist[y] = nd
                        heapq.heappush(pq, (nd, hops + 1, y))
            return False

        def compute_priority(v: str) -> tuple[int, list[tuple[str, str, float, _CHEdge, _CHEdge]]]:
            in_nbrs = [(u, ce) for u, ce in work_in[v].items() if u not in contracted]
            out_nbrs = [(w, ce) for w, ce in work_out[v].items() if w not in contracted]
            needed: list[tuple[str, str, float, _CHEdge, _CHEdge]] = []
            for u, ce_uv in in_nbrs:
                for w, ce_vw in out_nbrs:
                    if u == w:
                        continue
                    sc_cost = ce_uv.cost + ce_vw.cost
                    if not witness_exists(u, w, v, sc_cost):
                        needed.append((u, w, sc_cost, ce_uv, ce_vw))
            edge_diff = len(needed) - (len(in_nbrs) + len(out_nbrs))
            prio = edge_diff * 4 + contracted_neighbors[v] * 2 + level[v]
            return prio, needed

        pq: list[tuple[int, str]] = []
        for n in nodes:
            p, _ = compute_priority(n)
            heapq.heappush(pq, (p, n))

        order_idx = 0
        while pq:
            p, v = heapq.heappop(pq)
            if v in contracted:
                continue
            new_p, needed = compute_priority(v)
            if pq and new_p > pq[0][0]:
                heapq.heappush(pq, (new_p, v))
                continue

            # Contract v
            self.rank[v] = order_idx
            order_idx += 1
            contracted.add(v)

            # Save upward & downward edges from v to higher-ranked (uncontracted) neighbors
            for w, ce in work_out[v].items():
                if w not in contracted:
                    self.up_adj[v].append(ce)
                    contracted_neighbors[w] += 1
                    level[w] = max(level[w], level[v] + 1)
            for u, ce in work_in[v].items():
                if u not in contracted:
                    # ce.to is u, representing original direction u -> v
                    self.down_adj[v].append(ce)
                    contracted_neighbors[u] += 1
                    level[u] = max(level[u], level[v] + 1)

            # Add shortcuts
            for u, w, sc_cost, ce_uv, ce_vw in needed:
                # Forward shortcut u -> w
                existing_f = work_out[u].get(w)
                # Note: ce_uv in work_in[v] has .to == u, so store forward edge representing u->v
                fwd_left = _CHEdge(
                    to=v,
                    cost=ce_uv.cost,
                    is_shortcut=ce_uv.is_shortcut,
                    edge_id=ce_uv.edge_id,
                    mid=ce_uv.mid,
                    left=ce_uv.left,
                    right=ce_uv.right,
                )
                if existing_f is None or sc_cost < existing_f.cost:
                    sc_f = _CHEdge(to=w, cost=sc_cost, is_shortcut=True, mid=v, left=fwd_left, right=ce_vw)
                    work_out[u][w] = sc_f
                    work_in[w][u] = _CHEdge(to=u, cost=sc_cost, is_shortcut=True, mid=v, left=fwd_left, right=ce_vw)
                    self.shortcut_count += 1

        self.preprocessing_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def _unpack_fwd(self, ce: _CHEdge, out: list[str]) -> None:
        if not ce.is_shortcut:
            if ce.edge_id:
                out.append(ce.edge_id)
            return
        if ce.left:
            self._unpack_fwd(ce.left, out)
        if ce.right:
            self._unpack_fwd(ce.right, out)

    def query(self, src: str, dst: str) -> RouteResult:
        t0 = time.perf_counter()
        if src == dst:
            return self.graph.make_route_result("contraction_hierarchies", [src], [], 0.0, 1, 0, 0.0, self.preprocessing_time_ms)

        df: dict[str, float] = {src: 0.0}
        db: dict[str, float] = {dst: 0.0}
        pf: dict[str, tuple[str, _CHEdge]] = {}
        pb: dict[str, tuple[str, _CHEdge]] = {}
        pq_f: list[tuple[float, str]] = [(0.0, src)]
        pq_b: list[tuple[float, str]] = [(0.0, dst)]
        vis_f: set[str] = set()
        vis_b: set[str] = set()

        mu = math.inf
        meet: str | None = None
        relaxations = 0

        while pq_f or pq_b:
            if pq_f and (not pq_b or pq_f[0][0] <= pq_b[0][0]):
                du, u = heapq.heappop(pq_f)
                if du > mu:
                    if not pq_b or pq_b[0][0] > mu:
                        break
                    continue
                if u in vis_f:
                    continue
                vis_f.add(u)
                if u in db and du + db[u] < mu:
                    mu = du + db[u]
                    meet = u
                for ce in self.up_adj.get(u, ()):
                    nd = du + ce.cost
                    relaxations += 1
                    if nd < df.get(ce.to, math.inf):
                        df[ce.to] = nd
                        pf[ce.to] = (u, ce)
                        heapq.heappush(pq_f, (nd, ce.to))
            elif pq_b:
                dv, v = heapq.heappop(pq_b)
                if dv > mu:
                    if not pq_f or pq_f[0][0] > mu:
                        break
                    continue
                if v in vis_b:
                    continue
                vis_b.add(v)
                if v in df and df[v] + dv < mu:
                    mu = df[v] + dv
                    meet = v
                for ce in self.down_adj.get(v, ()):
                    # ce represents edge ce.to -> v (with rank[ce.to] > rank[v])
                    nd = dv + ce.cost
                    relaxations += 1
                    if nd < db.get(ce.to, math.inf):
                        db[ce.to] = nd
                        pb[ce.to] = (v, ce)
                        heapq.heappush(pq_b, (nd, ce.to))

        dt_ms = (time.perf_counter() - t0) * 1000.0
        explored = len(vis_f | vis_b)
        if meet is None or math.isinf(mu):
            return self.graph.make_route_result("contraction_hierarchies", [], [], math.inf, explored, relaxations, dt_ms, self.preprocessing_time_ms)

        # Reconstruct & unpack shortcuts
        fwd_chunks: list[_CHEdge] = []
        cur = meet
        while cur != src:
            prev_u, ce = pf[cur]
            fwd_chunks.append(ce)
            cur = prev_u
        fwd_chunks.reverse()

        bwd_chunks: list[_CHEdge] = []
        cur = meet
        while cur != dst:
            next_v, ce = pb[cur]
            bwd_chunks.append(ce)
            cur = next_v

        edge_ids: list[str] = []
        for ce in fwd_chunks:
            self._unpack_fwd(ce, edge_ids)
        for ce in bwd_chunks:
            self._unpack_fwd(ce, edge_ids)

        nodes = [src] + [self.graph.edges[eid].v for eid in edge_ids]
        return self.graph.make_route_result(
            "contraction_hierarchies",
            nodes,
            edge_ids,
            mu,
            explored_nodes=explored,
            relaxations=relaxations,
            query_time_ms=dt_ms,
            preprocessing_time_ms=self.preprocessing_time_ms,
            metadata={"shortcuts": self.shortcut_count, "meeting_node": meet},
        )


# ---------------------------------------------------------------------------
# 2. Customizable Contraction Hierarchies (CCH)
# ---------------------------------------------------------------------------

class CustomizableContractionHierarchies:
    """
    CCH (Dibbelt, Strasser, Wagner 2016):
    1) Metric-independent chordal ordering & upward triangle skeleton
    2) Fast bottom-up lower-triangle weight customization
    3) Upward bidirectional query + unpacking
    """

    def __init__(self, graph: RoadGraph) -> None:
        self.graph = graph
        self.rank: dict[str, int] = {}
        self.order: list[str] = []
        self.up_nbrs: dict[str, list[str]] = {n: [] for n in graph.nodes}
        # Weight tables: (u, w) with rank[u] < rank[w]
        self.up_cost: dict[tuple[str, str], float] = {}
        self.down_cost: dict[tuple[str, str], float] = {}
        self.up_unpack: dict[tuple[str, str], tuple[str, ...]] = {}
        self.down_unpack: dict[tuple[str, str], tuple[str, ...]] = {}
        self.topo_time_ms: float = 0.0
        self.custom_time_ms: float = 0.0
        self._build_topology()
        self.customize()

    def _build_topology(self) -> None:
        t0 = time.perf_counter()
        nodes = list(self.graph.nodes.keys())
        skel: dict[str, set[str]] = {n: set() for n in nodes}
        for e in self.graph.edges.values():
            if e.u != e.v:
                skel[e.u].add(e.v)
                skel[e.v].add(e.u)

        remaining = set(nodes)
        order: list[str] = []
        up_sets: dict[str, set[str]] = {n: set() for n in nodes}

        # Minimum-degree elimination builds chordal supergraph
        while remaining:
            u = min(remaining, key=lambda x: (len(skel[x] & remaining), x))
            remaining.remove(u)
            order.append(u)
            nbrs = sorted(skel[u] & remaining)
            up_sets[u].update(nbrs)
            for i in range(len(nbrs)):
                a = nbrs[i]
                for j in range(i + 1, len(nbrs)):
                    b = nbrs[j]
                    skel[a].add(b)
                    skel[b].add(a)

        self.order = order
        self.rank = {n: i for i, n in enumerate(order)}
        self.up_nbrs = {n: sorted(up_sets[n], key=lambda x: self.rank[x]) for n in nodes}
        self.topo_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def customize(self, traffic_mults: dict[str, float] | None = None, closed_edges: set[str] | None = None) -> None:
        t0 = time.perf_counter()
        self.up_cost.clear()
        self.down_cost.clear()
        self.up_unpack.clear()
        self.down_unpack.clear()

        for u in self.order:
            for w in self.up_nbrs[u]:
                self.up_cost[(u, w)] = math.inf
                self.down_cost[(u, w)] = math.inf
                self.up_unpack[(u, w)] = ()
                self.down_unpack[(u, w)] = ()

        # Seed direct edges
        for e in self.graph.edges.values():
            w_cost = self.graph.edge_cost(e, "time", traffic_mults, closed_edges)
            if math.isinf(w_cost) or e.u == e.v:
                continue
            if self.rank[e.u] < self.rank[e.v]:
                pair = (e.u, e.v)
                if w_cost < self.up_cost[pair]:
                    self.up_cost[pair] = w_cost
                    self.up_unpack[pair] = ("E", e.id)
            else:
                pair = (e.v, e.u)
                if w_cost < self.down_cost[pair]:
                    self.down_cost[pair] = w_cost
                    self.down_unpack[pair] = ("E", e.id)

        # Bottom-up lower-triangle customization
        for x in self.order:
            nbrs = self.up_nbrs[x]
            m = len(nbrs)
            for i in range(m):
                u = nbrs[i]
                dxu = self.down_cost[(x, u)]
                uxu = self.up_cost[(x, u)]
                for j in range(i + 1, m):
                    w = nbrs[j]  # guaranteed rank[u] < rank[w] because nbrs sorted by rank
                    # Lower triangle (x, u, w): u -> x -> w (upward u->w) and w -> x -> u (downward w->u)
                    cand_up = dxu + self.up_cost[(x, w)]
                    if cand_up < self.up_cost[(u, w)]:
                        self.up_cost[(u, w)] = cand_up
                        self.up_unpack[(u, w)] = ("S", x)
                    cand_down = self.down_cost[(x, w)] + uxu
                    if cand_down < self.down_cost[(u, w)]:
                        self.down_cost[(u, w)] = cand_down
                        self.down_unpack[(u, w)] = ("S", x)

        self.custom_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def _unpack_up(self, u: str, w: str, out: list[str]) -> None:
        tag = self.up_unpack[(u, w)]
        if tag[0] == "E":
            out.append(tag[1])
        else:
            x = tag[1]
            self._unpack_down(x, u, out)
            self._unpack_up(x, w, out)

    def _unpack_down(self, u: str, w: str, out: list[str]) -> None:
        """Unpacks edge w -> u where rank[u] < rank[w]."""
        tag = self.down_unpack[(u, w)]
        if tag[0] == "E":
            out.append(tag[1])
        else:
            x = tag[1]
            self._unpack_down(x, w, out)
            self._unpack_up(x, u, out)

    def query(self, src: str, dst: str, traffic_mults: dict[str, float] | None = None) -> RouteResult:
        t0 = time.perf_counter()
        if src == dst:
            return self.graph.make_route_result("cch", [src], [], 0.0, 1, 0, 0.0, self.topo_time_ms + self.custom_time_ms)

        df: dict[str, float] = {src: 0.0}
        db: dict[str, float] = {dst: 0.0}
        pf: dict[str, str] = {}
        pb: dict[str, str] = {}
        pq_f: list[tuple[float, str]] = [(0.0, src)]
        pq_b: list[tuple[float, str]] = [(0.0, dst)]
        vis_f: set[str] = set()
        vis_b: set[str] = set()

        mu = math.inf
        meet: str | None = None
        relaxations = 0

        while pq_f or pq_b:
            if pq_f and (not pq_b or pq_f[0][0] <= pq_b[0][0]):
                du, u = heapq.heappop(pq_f)
                if du > mu:
                    if not pq_b or pq_b[0][0] > mu:
                        break
                    continue
                if u in vis_f:
                    continue
                vis_f.add(u)
                if u in db and du + db[u] < mu:
                    mu = du + db[u]
                    meet = u
                for w in self.up_nbrs[u]:
                    c = self.up_cost[(u, w)]
                    if math.isinf(c):
                        continue
                    nd = du + c
                    relaxations += 1
                    if nd < df.get(w, math.inf):
                        df[w] = nd
                        pf[w] = u
                        heapq.heappush(pq_f, (nd, w))
            elif pq_b:
                dv, v = heapq.heappop(pq_b)
                if dv > mu:
                    if not pq_f or pq_f[0][0] > mu:
                        break
                    continue
                if v in vis_b:
                    continue
                vis_b.add(v)
                if v in df and df[v] + dv < mu:
                    mu = df[v] + dv
                    meet = v
                for w in self.up_nbrs[v]:
                    c = self.down_cost[(v, w)]
                    if math.isinf(c):
                        continue
                    nd = dv + c
                    relaxations += 1
                    if nd < db.get(w, math.inf):
                        db[w] = nd
                        pb[w] = v
                        heapq.heappush(pq_b, (nd, w))

        dt_ms = (time.perf_counter() - t0) * 1000.0
        explored = len(vis_f | vis_b)
        if meet is None or math.isinf(mu):
            return self.graph.make_route_result("cch", [], [], math.inf, explored, relaxations, dt_ms, self.topo_time_ms + self.custom_time_ms)

        fwd_pairs: list[tuple[str, str]] = []
        cur = meet
        while cur != src:
            prev = pf[cur]
            fwd_pairs.append((prev, cur))
            cur = prev
        fwd_pairs.reverse()

        bwd_pairs: list[tuple[str, str]] = []
        cur = meet
        while cur != dst:
            nxt = pb[cur]
            bwd_pairs.append((nxt, cur))  # rank[nxt] < rank[cur]; path goes cur -> nxt (downward)
            cur = nxt

        edge_ids: list[str] = []
        for u, w in fwd_pairs:
            self._unpack_up(u, w, edge_ids)
        for lower, higher in bwd_pairs:
            # path goes from higher -> lower (downward)
            self._unpack_down(lower, higher, edge_ids)

        nodes = [src] + [self.graph.edges[eid].v for eid in edge_ids]
        return self.graph.make_route_result(
            "cch",
            nodes,
            edge_ids,
            mu,
            explored_nodes=explored,
            relaxations=relaxations,
            query_time_ms=dt_ms,
            preprocessing_time_ms=round(self.topo_time_ms + self.custom_time_ms, 4),
            traffic_mults=traffic_mults,
            metadata={"topo_ms": self.topo_time_ms, "custom_ms": self.custom_time_ms, "chordal_edges": len(self.up_cost)},
        )


# ---------------------------------------------------------------------------
# 3. Customizable Route Planning (CRP / Multi-Level Dijkstra)
# ---------------------------------------------------------------------------

class CustomizableRoutePlanning:
    """CRP (Delling et al., 2011): Recursive spatial partitioning + cell boundary overlay cliques."""

    def __init__(self, graph: RoadGraph, max_cell_size: int = 8) -> None:
        self.graph = graph
        self.max_cell_size = max_cell_size
        self.cell_of: dict[str, int] = {}
        self.cells: dict[int, set[str]] = {}
        self.boundary_nodes: set[str] = set()
        self.cell_boundaries: dict[int, list[str]] = {}
        # Overlay edges within cell: u_boundary -> [(v_boundary, cost, edge_path)]
        self.overlay_fwd: dict[str, list[tuple[str, float, tuple[str, ...]]]] = {}
        self.overlay_bwd: dict[str, list[tuple[str, float, tuple[str, ...]]]] = {}
        self.partition_time_ms: float = 0.0
        self.custom_time_ms: float = 0.0
        self._partition()
        self.customize()

    def _partition(self) -> None:
        t0 = time.perf_counter()
        all_nodes = list(self.graph.nodes.keys())
        cells_list: list[list[str]] = []

        def split(group: list[str], depth: int) -> None:
            if len(group) <= self.max_cell_size:
                cells_list.append(group)
                return
            key_fn = (lambda nid: self.graph.nodes[nid].lat) if depth % 2 == 0 else (lambda nid: self.graph.nodes[nid].lon)
            ordered = sorted(group, key=key_fn)
            mid = len(ordered) // 2
            split(ordered[:mid], depth + 1)
            split(ordered[mid:], depth + 1)

        split(all_nodes, 0)
        for cid, members in enumerate(cells_list):
            self.cells[cid] = set(members)
            for nid in members:
                self.cell_of[nid] = cid

        self.boundary_nodes.clear()
        for e in self.graph.edges.values():
            if self.cell_of[e.u] != self.cell_of[e.v]:
                self.boundary_nodes.add(e.u)
                self.boundary_nodes.add(e.v)

        for cid, members in self.cells.items():
            self.cell_boundaries[cid] = sorted(b for b in members if b in self.boundary_nodes)

        self.partition_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def customize(self, traffic_mults: dict[str, float] | None = None, closed_edges: set[str] | None = None) -> None:
        t0 = time.perf_counter()
        self.overlay_fwd = {b: [] for b in self.boundary_nodes}
        self.overlay_bwd = {b: [] for b in self.boundary_nodes}

        for cid, members in self.cells.items():
            b_nodes = self.cell_boundaries[cid]
            b_set = set(b_nodes)
            for b_src in b_nodes:
                dist: dict[str, float] = {b_src: 0.0}
                prev_node: dict[str, str] = {}
                prev_edge: dict[str, str] = {}
                pq: list[tuple[float, str]] = [(0.0, b_src)]
                vis: set[str] = set()
                while pq:
                    du, u = heapq.heappop(pq)
                    if u in vis:
                        continue
                    vis.add(u)
                    for e in self.graph.adj.get(u, ()):
                        if e.v not in members:
                            continue
                        w = self.graph.edge_cost(e, "time", traffic_mults, closed_edges)
                        if math.isinf(w):
                            continue
                        nd = du + w
                        if nd < dist.get(e.v, math.inf):
                            dist[e.v] = nd
                            prev_node[e.v] = u
                            prev_edge[e.v] = e.id
                            heapq.heappush(pq, (nd, e.v))

                for b_dst in b_nodes:
                    if b_dst == b_src or b_dst not in dist:
                        continue
                    # Reconstruct internal edge sequence
                    edges: list[str] = []
                    cur = b_dst
                    while cur != b_src:
                        edges.append(prev_edge[cur])
                        cur = prev_node[cur]
                    edges.reverse()
                    ep = tuple(edges)
                    self.overlay_fwd[b_src].append((b_dst, dist[b_dst], ep))
                    self.overlay_bwd[b_dst].append((b_src, dist[b_dst], ep))

        self.custom_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def query(
        self,
        src: str,
        dst: str,
        traffic_mults: dict[str, float] | None = None,
        closed_edges: set[str] | None = None,
    ) -> RouteResult:
        t0 = time.perf_counter()
        if src == dst:
            return self.graph.make_route_result("crp", [src], [], 0.0, 1, 0, 0.0, self.partition_time_ms + self.custom_time_ms)

        c_src = self.cell_of[src]
        c_dst = self.cell_of[dst]

        df: dict[str, float] = {src: 0.0}
        db: dict[str, float] = {dst: 0.0}
        pf: dict[str, tuple[str, tuple[str, ...]]] = {}
        pb: dict[str, tuple[str, tuple[str, ...]]] = {}
        pq_f: list[tuple[float, str]] = [(0.0, src)]
        pq_b: list[tuple[float, str]] = [(0.0, dst)]
        vis_f: set[str] = set()
        vis_b: set[str] = set()

        mu = math.inf
        meet: str | None = None
        relaxations = 0

        def expand_fwd(u: str, du: float) -> list[tuple[str, float, tuple[str, ...]]]:
            cid = self.cell_of[u]
            out: list[tuple[str, float, tuple[str, ...]]] = []
            if cid == c_src or cid == c_dst:
                for e in self.graph.adj.get(u, ()):
                    w = self.graph.edge_cost(e, "time", traffic_mults, closed_edges)
                    if not math.isinf(w):
                        out.append((e.v, w, (e.id,)))
            else:
                # In transit cells, stay on boundary overlay + cross-cell boundary links
                for e in self.graph.adj.get(u, ()):
                    if self.cell_of[e.v] != cid:
                        w = self.graph.edge_cost(e, "time", traffic_mults, closed_edges)
                        if not math.isinf(w):
                            out.append((e.v, w, (e.id,)))
                for v_b, c, ep in self.overlay_fwd.get(u, ()):
                    out.append((v_b, c, ep))
            return out

        def expand_bwd(v: str, dv: float) -> list[tuple[str, float, tuple[str, ...]]]:
            cid = self.cell_of[v]
            out: list[tuple[str, float, tuple[str, ...]]] = []
            if cid == c_src or cid == c_dst:
                for e in self.graph.radj.get(v, ()):
                    w = self.graph.edge_cost(e, "time", traffic_mults, closed_edges)
                    if not math.isinf(w):
                        out.append((e.u, w, (e.id,)))
            else:
                for e in self.graph.radj.get(v, ()):
                    if self.cell_of[e.u] != cid:
                        w = self.graph.edge_cost(e, "time", traffic_mults, closed_edges)
                        if not math.isinf(w):
                            out.append((e.u, w, (e.id,)))
                for u_b, c, ep in self.overlay_bwd.get(v, ()):
                    out.append((u_b, c, ep))
            return out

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
                for nxt, w, ep in expand_fwd(u, du):
                    nd = du + w
                    relaxations += 1
                    if nd < df.get(nxt, math.inf):
                        df[nxt] = nd
                        pf[nxt] = (u, ep)
                        heapq.heappush(pq_f, (nd, nxt))
                        if nxt in db and nd + db[nxt] < mu:
                            mu = nd + db[nxt]
                            meet = nxt
            else:
                dv, v = heapq.heappop(pq_b)
                if v in vis_b:
                    continue
                vis_b.add(v)
                if v in df and df[v] + dv < mu:
                    mu = df[v] + dv
                    meet = v
                for prev_n, w, ep in expand_bwd(v, dv):
                    nd = dv + w
                    relaxations += 1
                    if nd < db.get(prev_n, math.inf):
                        db[prev_n] = nd
                        pb[prev_n] = (v, ep)
                        heapq.heappush(pq_b, (nd, prev_n))
                        if prev_n in df and df[prev_n] + nd < mu:
                            mu = df[prev_n] + nd
                            meet = prev_n

        dt_ms = (time.perf_counter() - t0) * 1000.0
        explored = len(vis_f | vis_b)
        if meet is None or math.isinf(mu):
            return self.graph.make_route_result("crp", [], [], math.inf, explored, relaxations, dt_ms, self.partition_time_ms + self.custom_time_ms)

        fwd_eps: list[tuple[str, ...]] = []
        cur = meet
        while cur != src:
            prev_n, ep = pf[cur]
            fwd_eps.append(ep)
            cur = prev_n
        fwd_eps.reverse()

        edge_ids: list[str] = []
        for ep in fwd_eps:
            edge_ids.extend(ep)
        cur = meet
        while cur != dst:
            nxt_n, ep = pb[cur]
            edge_ids.extend(ep)
            cur = nxt_n

        nodes = [src] + [self.graph.edges[eid].v for eid in edge_ids]
        return self.graph.make_route_result(
            "crp",
            nodes,
            edge_ids,
            mu,
            explored_nodes=explored,
            relaxations=relaxations,
            query_time_ms=dt_ms,
            preprocessing_time_ms=round(self.partition_time_ms + self.custom_time_ms, 4),
            traffic_mults=traffic_mults,
            metadata={"cells": len(self.cells), "boundary_nodes": len(self.boundary_nodes), "partition_ms": self.partition_time_ms, "custom_ms": self.custom_time_ms},
        )


# ---------------------------------------------------------------------------
# 4. ALT (A*, Landmarks, and Triangle Inequality)
# ---------------------------------------------------------------------------

class ALTIndex:
    """ALT (Goldberg & Harrelson, 2005): Farthest-first landmarks + triangle inequality lower bounds."""

    def __init__(self, graph: RoadGraph, num_landmarks: int = 6) -> None:
        self.graph = graph
        self.landmarks: list[str] = []
        self.dist_from_L: dict[str, dict[str, float]] = {}
        self.dist_to_L: dict[str, dict[str, float]] = {}
        self.preprocessing_time_ms: float = 0.0
        self._build(num_landmarks)

    def _sssp(self, start: str, reverse: bool = False) -> dict[str, float]:
        dist: dict[str, float] = {start: 0.0}
        pq: list[tuple[float, str]] = [(0.0, start)]
        vis: set[str] = set()
        while pq:
            du, u = heapq.heappop(pq)
            if u in vis:
                continue
            vis.add(u)
            edges = self.graph.radj.get(u, ()) if reverse else self.graph.adj.get(u, ())
            for e in edges:
                nxt = e.u if reverse else e.v
                nd = du + e.base_time_s
                if nd < dist.get(nxt, math.inf):
                    dist[nxt] = nd
                    heapq.heappush(pq, (nd, nxt))
        return dist

    def _build(self, num_landmarks: int) -> None:
        t0 = time.perf_counter()
        nodes = self.graph.node_ids()
        if not nodes:
            return
        # Farthest-first selection
        first = nodes[0]
        d0 = self._sssp(first)
        l1 = max(nodes, key=lambda n: d0.get(n, -1.0))
        self.landmarks = [l1]
        min_d = {n: math.inf for n in nodes}

        while len(self.landmarks) < min(num_landmarks, len(nodes)):
            last = self.landmarks[-1]
            df = self._sssp(last, reverse=False)
            dt = self._sssp(last, reverse=True)
            self.dist_from_L[last] = df
            self.dist_to_L[last] = dt
            for n in nodes:
                min_d[n] = min(min_d[n], df.get(n, math.inf))
            nxt_l = max((n for n in nodes if n not in self.landmarks), key=lambda n: min_d.get(n, -1.0))
            self.landmarks.append(nxt_l)

        last = self.landmarks[-1]
        if last not in self.dist_from_L:
            self.dist_from_L[last] = self._sssp(last, reverse=False)
            self.dist_to_L[last] = self._sssp(last, reverse=True)

        self.preprocessing_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def lower_bound(self, v: str, t: str) -> float:
        best = 0.0
        for L in self.landmarks:
            d_lt = self.dist_from_L[L].get(t, math.inf)
            d_lv = self.dist_from_L[L].get(v, math.inf)
            if not math.isinf(d_lt) and not math.isinf(d_lv):
                best = max(best, d_lt - d_lv)
            d_vl = self.dist_to_L[L].get(v, math.inf)
            d_tl = self.dist_to_L[L].get(t, math.inf)
            if not math.isinf(d_vl) and not math.isinf(d_tl):
                best = max(best, d_vl - d_tl)
        return best

    def query(
        self,
        src: str,
        dst: str,
        traffic_mults: dict[str, float] | None = None,
        closed_edges: set[str] | None = None,
    ) -> RouteResult:
        # Note: triangle inequality lower bound remains admissible whenever traffic_mults >= 1.0!
        t0 = time.perf_counter()
        g_score: dict[str, float] = {src: 0.0}
        prev_node: dict[str, str] = {}
        prev_edge: dict[str, str] = {}
        pq: list[tuple[float, float, str]] = [(self.lower_bound(src, dst), 0.0, src)]
        closed: set[str] = set()
        relaxations = 0

        while pq:
            _, gu, u = heapq.heappop(pq)
            if u in closed:
                continue
            closed.add(u)
            if u == dst:
                break
            for e in self.graph.adj.get(u, ()):
                w = self.graph.edge_cost(e, "time", traffic_mults, closed_edges)
                if math.isinf(w):
                    continue
                ng = gu + w
                relaxations += 1
                if ng < g_score.get(e.v, math.inf):
                    g_score[e.v] = ng
                    prev_node[e.v] = u
                    prev_edge[e.v] = e.id
                    heapq.heappush(pq, (ng + self.lower_bound(e.v, dst), ng, e.v))

        dt_ms = (time.perf_counter() - t0) * 1000.0
        if dst not in g_score:
            return self.graph.make_route_result("alt", [], [], math.inf, len(closed), relaxations, dt_ms, self.preprocessing_time_ms)

        nodes = [dst]
        edges: list[str] = []
        cur = dst
        while cur != src:
            edges.append(prev_edge[cur])
            cur = prev_node[cur]
            nodes.append(cur)
        nodes.reverse()
        edges.reverse()
        return self.graph.make_route_result(
            "alt",
            nodes,
            edges,
            g_score[dst],
            explored_nodes=len(closed),
            relaxations=relaxations,
            query_time_ms=dt_ms,
            preprocessing_time_ms=self.preprocessing_time_ms,
            traffic_mults=traffic_mults,
            metadata={"landmarks": self.landmarks},
        )


# ---------------------------------------------------------------------------
# 5. Hub Labeling (2-Hop Pruned Landmark Labeling)
# ---------------------------------------------------------------------------

class HubLabelingIndex:
    """2-Hop Pruned Landmark Labeling (Akiba et al., 2013) for directed weighted road graphs."""

    def __init__(self, graph: RoadGraph) -> None:
        self.graph = graph
        # labels sorted by hub_rank: node -> [(hub_rank, hub_id, dist, edge_tuple)]
        self.L_out: dict[str, list[tuple[int, str, float, tuple[str, ...]]]] = {n: [] for n in graph.nodes}
        self.L_in: dict[str, list[tuple[int, str, float, tuple[str, ...]]]] = {n: [] for n in graph.nodes}
        self.preprocessing_time_ms: float = 0.0
        self._build()

    def _label_dist(self, u: str, v: str) -> float:
        la = self.L_out[u]
        lb = self.L_in[v]
        i = j = 0
        best = math.inf
        while i < len(la) and j < len(lb):
            ra, _, da, _ = la[i]
            rb, _, db, _ = lb[j]
            if ra == rb:
                if da + db < best:
                    best = da + db
                i += 1
                j += 1
            elif ra < rb:
                i += 1
            else:
                j += 1
        return best

    def _build(self) -> None:
        t0 = time.perf_counter()
        # Order nodes by degree descending (hubs first)
        hub_order = sorted(
            self.graph.nodes.keys(),
            key=lambda n: (len(self.graph.adj[n]) + len(self.graph.radj[n])),
            reverse=True,
        )

        for r_idx, h in enumerate(hub_order):
            # Forward pruned Dijkstra from h -> populates L_in[v]
            df: dict[str, float] = {h: 0.0}
            pf_node: dict[str, str] = {}
            pf_edge: dict[str, str] = {}
            pq: list[tuple[float, str]] = [(0.0, h)]
            vis: set[str] = set()
            while pq:
                du, u = heapq.heappop(pq)
                if u in vis:
                    continue
                vis.add(u)
                if self._label_dist(h, u) <= du + 1e-9:
                    continue
                # Reconstruct path h -> u
                edges: list[str] = []
                cur = u
                while cur != h:
                    edges.append(pf_edge[cur])
                    cur = pf_node[cur]
                edges.reverse()
                self.L_in[u].append((r_idx, h, du, tuple(edges)))

                for e in self.graph.adj.get(u, ()):
                    nd = du + e.base_time_s
                    if nd < df.get(e.v, math.inf):
                        df[e.v] = nd
                        pf_node[e.v] = u
                        pf_edge[e.v] = e.id
                        heapq.heappush(pq, (nd, e.v))

            # Backward pruned Dijkstra into h -> populates L_out[u]
            db: dict[str, float] = {h: 0.0}
            pb_node: dict[str, str] = {}
            pb_edge: dict[str, str] = {}
            pq = [(0.0, h)]
            vis = set()
            while pq:
                dv, v = heapq.heappop(pq)
                if v in vis:
                    continue
                vis.add(v)
                if self._label_dist(v, h) <= dv + 1e-9:
                    continue
                edges = []
                cur = v
                while cur != h:
                    edges.append(pb_edge[cur])
                    cur = pb_node[cur]
                self.L_out[v].append((r_idx, h, dv, tuple(edges)))

                for e in self.graph.radj.get(v, ()):
                    nd = dv + e.base_time_s
                    if nd < db.get(e.u, math.inf):
                        db[e.u] = nd
                        pb_node[e.u] = v
                        pb_edge[e.u] = e.id
                        heapq.heappush(pq, (nd, e.u))

        self.preprocessing_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def query(self, src: str, dst: str) -> RouteResult:
        t0 = time.perf_counter()
        if src == dst:
            return self.graph.make_route_result("hub_labeling", [src], [], 0.0, 1, 0, 0.0, self.preprocessing_time_ms)

        la = self.L_out[src]
        lb = self.L_in[dst]
        i = j = 0
        best = math.inf
        best_hub = ""
        best_ep_a: tuple[str, ...] = ()
        best_ep_b: tuple[str, ...] = ()
        comparisons = 0

        while i < len(la) and j < len(lb):
            comparisons += 1
            ra, hub_a, da, ep_a = la[i]
            rb, _, db, ep_b = lb[j]
            if ra == rb:
                if da + db < best:
                    best = da + db
                    best_hub = hub_a
                    best_ep_a = ep_a
                    best_ep_b = ep_b
                i += 1
                j += 1
            elif ra < rb:
                i += 1
            else:
                j += 1

        dt_ms = (time.perf_counter() - t0) * 1000.0
        if math.isinf(best):
            return self.graph.make_route_result("hub_labeling", [], [], math.inf, comparisons, 0, dt_ms, self.preprocessing_time_ms)

        edge_ids = list(best_ep_a) + list(best_ep_b)
        nodes = [src] + [self.graph.edges[eid].v for eid in edge_ids]
        avg_label = round(
            (sum(len(v) for v in self.L_out.values()) + sum(len(v) for v in self.L_in.values()))
            / max(1, 2 * len(self.graph.nodes)),
            2,
        )
        return self.graph.make_route_result(
            "hub_labeling",
            nodes,
            edge_ids,
            best,
            explored_nodes=comparisons,
            relaxations=0,
            query_time_ms=dt_ms,
            preprocessing_time_ms=self.preprocessing_time_ms,
            metadata={"meeting_hub": best_hub, "avg_label_size": avg_label, "src_label": len(la), "dst_label": len(lb)},
        )


# ---------------------------------------------------------------------------
# 6. Transit Node Routing (TNR)
# ---------------------------------------------------------------------------

class TransitNodeRoutingIndex:
    """
    Transit Node Routing (Bast et al., 2007):
    - Top highway/interchange transit node set T
    - All-pairs distance & path table D(T_i, T_j)
    - Forward & Backward Access Nodes A_f(u), A_b(v) with exact non-transit search space locality filter
    """

    def __init__(self, graph: RoadGraph, num_transit_nodes: int = 14) -> None:
        self.graph = graph
        self.transit_nodes: set[str] = set()
        self.transit_table: dict[tuple[str, str], tuple[float, tuple[str, ...]]] = {}
        self.access_fwd: dict[str, list[tuple[str, float, tuple[str, ...]]]] = {}
        self.access_bwd: dict[str, list[tuple[str, float, tuple[str, ...]]]] = {}
        self.local_space_fwd: dict[str, set[str]] = {}
        self.local_space_bwd: dict[str, set[str]] = {}
        self.preprocessing_time_ms: float = 0.0
        self._build(num_transit_nodes)

    def _build(self, k: int) -> None:
        t0 = time.perf_counter()
        # Select transit nodes favoring hubs, interchanges, cities, and high degree
        type_weight = {"city": 4, "hub": 4, "interchange": 3, "toll": 2, "ghat": 1, "junction": 1}
        ranked = sorted(
            self.graph.nodes.keys(),
            key=lambda n: (
                type_weight.get(self.graph.nodes[n].node_type, 1) * 3
                + len(self.graph.adj[n])
                + len(self.graph.radj[n])
            ),
            reverse=True,
        )
        self.transit_nodes = set(ranked[: min(k, len(ranked))])

        # Precompute transit distance table D(ti, tj)
        for ti in self.transit_nodes:
            dist: dict[str, float] = {ti: 0.0}
            p_node: dict[str, str] = {}
            p_edge: dict[str, str] = {}
            pq: list[tuple[float, str]] = [(0.0, ti)]
            vis: set[str] = set()
            while pq:
                du, u = heapq.heappop(pq)
                if u in vis:
                    continue
                vis.add(u)
                for e in self.graph.adj.get(u, ()):
                    nd = du + e.base_time_s
                    if nd < dist.get(e.v, math.inf):
                        dist[e.v] = nd
                        p_node[e.v] = u
                        p_edge[e.v] = e.id
                        heapq.heappush(pq, (nd, e.v))
            for tj in self.transit_nodes:
                if tj in dist:
                    edges: list[str] = []
                    cur = tj
                    while cur != ti:
                        edges.append(p_edge[cur])
                        cur = p_node[cur]
                    edges.reverse()
                    self.transit_table[(ti, tj)] = (dist[tj], tuple(edges))

        # Compute forward & backward access nodes (stop expanding at transit nodes)
        for u in self.graph.nodes:
            # Forward access
            dist_f: dict[str, float] = {u: 0.0}
            pn_f: dict[str, str] = {}
            pe_f: dict[str, str] = {}
            pq_f: list[tuple[float, str]] = [(0.0, u)]
            vis_f: set[str] = set()
            acc_f: list[tuple[str, float, tuple[str, ...]]] = []
            local_f: set[str] = set()

            while pq_f:
                dx, x = heapq.heappop(pq_f)
                if x in vis_f:
                    continue
                vis_f.add(x)
                if x in self.transit_nodes:
                    edges = []
                    cur = x
                    while cur != u:
                        edges.append(pe_f[cur])
                        cur = pn_f[cur]
                    edges.reverse()
                    acc_f.append((x, dx, tuple(edges)))
                    continue  # Do not expand past a transit node!
                local_f.add(x)
                for e in self.graph.adj.get(x, ()):
                    nd = dx + e.base_time_s
                    if nd < dist_f.get(e.v, math.inf):
                        dist_f[e.v] = nd
                        pn_f[e.v] = x
                        pe_f[e.v] = e.id
                        heapq.heappush(pq_f, (nd, e.v))

            self.access_fwd[u] = acc_f
            self.local_space_fwd[u] = local_f

            # Backward access
            dist_b: dict[str, float] = {u: 0.0}
            pn_b: dict[str, str] = {}
            pe_b: dict[str, str] = {}
            pq_b: list[tuple[float, str]] = [(0.0, u)]
            vis_b: set[str] = set()
            acc_b: list[tuple[str, float, tuple[str, ...]]] = []
            local_b: set[str] = set()

            while pq_b:
                dx, x = heapq.heappop(pq_b)
                if x in vis_b:
                    continue
                vis_b.add(x)
                if x in self.transit_nodes:
                    edges = []
                    cur = x
                    while cur != u:
                        edges.append(pe_b[cur])
                        cur = pn_b[cur]
                    acc_b.append((x, dx, tuple(edges)))
                    continue
                local_b.add(x)
                for e in self.graph.radj.get(x, ()):
                    nd = dx + e.base_time_s
                    if nd < dist_b.get(e.u, math.inf):
                        dist_b[e.u] = nd
                        pn_b[e.u] = x
                        pe_b[e.u] = e.id
                        heapq.heappush(pq_b, (nd, e.u))

            self.access_bwd[u] = acc_b
            self.local_space_bwd[u] = local_b

        self.preprocessing_time_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    def query(self, src: str, dst: str) -> RouteResult:
        t0 = time.perf_counter()
        if src == dst:
            return self.graph.make_route_result("transit_node_routing", [src], [], 0.0, 1, 0, 0.0, self.preprocessing_time_ms)

        # Locality filter: if local non-transit search spaces intersect, a transit-free path may be optimal
        is_local = bool(self.local_space_fwd[src] & self.local_space_bwd[dst])
        best = math.inf
        best_edges: list[str] = []
        best_pair: tuple[str, str] | None = None
        checks = 0

        for a, da, ep_a in self.access_fwd[src]:
            for b, db, ep_b in self.access_bwd[dst]:
                checks += 1
                entry = self.transit_table.get((a, b))
                if entry is None:
                    continue
                dt_ab, ep_ab = entry
                cand = da + dt_ab + db
                if cand < best:
                    best = cand
                    best_edges = list(ep_a) + list(ep_ab) + list(ep_b)
                    best_pair = (a, b)

        if is_local:
            local_res = bidirectional_dijkstra(self.graph, src, dst)
            if local_res.found and local_res.cost <= best + 1e-9:
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return self.graph.make_route_result(
                    "transit_node_routing",
                    local_res.node_path,
                    local_res.edge_ids,
                    local_res.cost,
                    explored_nodes=local_res.explored_nodes,
                    relaxations=local_res.relaxations,
                    query_time_ms=dt_ms,
                    preprocessing_time_ms=self.preprocessing_time_ms,
                    metadata={"mode": "local_fallback", "transit_nodes": len(self.transit_nodes)},
                )

        dt_ms = (time.perf_counter() - t0) * 1000.0
        if math.isinf(best):
            return self.graph.make_route_result("transit_node_routing", [], [], math.inf, checks, 0, dt_ms, self.preprocessing_time_ms)

        nodes = [src] + [self.graph.edges[eid].v for eid in best_edges]
        return self.graph.make_route_result(
            "transit_node_routing",
            nodes,
            best_edges,
            best,
            explored_nodes=checks,
            relaxations=0,
            query_time_ms=dt_ms,
            preprocessing_time_ms=self.preprocessing_time_ms,
            metadata={"mode": "transit_table", "access_pair": best_pair, "transit_nodes": len(self.transit_nodes)},
        )
