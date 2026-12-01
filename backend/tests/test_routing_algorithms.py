"""Comprehensive verification tests for all 4 families of routing & navigation algorithms."""

from __future__ import annotations

import math
import random
import unittest

from app.routing.core_search import (
    astar,
    bellman_ford,
    bidirectional_astar,
    bidirectional_dijkstra,
    build_floyd_warshall_table,
    build_johnsons_table,
    dijkstra,
    query_apsp_table,
)
from app.routing.engine import RoutingEngine


class TestSafeMilesRoutingAlgorithms(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = RoutingEngine()
        cls.graph = cls.engine.graph

    def test_core_and_speedup_algorithms_match_dijkstra_optimal(self) -> None:
        pairs = [
            ("panvel", "shivajinagar"),
            ("khopoli_expy", "katraj"),
            ("panvel", "bengaluru"),
            ("lonavala_town", "kolhapur"),
        ]
        exact_algs = [
            "dijkstra",
            "astar",
            "bidirectional_dijkstra",
            "bidirectional_astar",
            "bellman_ford",
            "floyd_warshall",
            "johnsons",
            "contraction_hierarchies",
            "cch",
            "crp",
            "alt",
            "hub_labeling",
            "transit_node_routing",
        ]
        for src, dst in pairs:
            base = dijkstra(self.graph, src, dst)
            self.assertTrue(base.found, f"No path for {src} -> {dst}")
            for alg in exact_algs:
                res = self.engine.run_single(src, dst, algorithm=alg)
                self.assertTrue(res.found, f"{alg} failed on {src} -> {dst}")
                self.assertAlmostEqual(
                    res.cost,
                    base.cost,
                    places=2,
                    msg=f"{alg} cost mismatch on {src}->{dst}: got {res.cost} vs dijkstra {base.cost}",
                )
                self.assertEqual(res.node_path[0], src)
                self.assertEqual(res.node_path[-1], dst)
                self.assertGreater(len(res.geometry), 1)
                self.assertGreater(len(res.instructions), 1)

    def test_bellman_ford_and_johnsons_negative_ev_energy_weights(self) -> None:
        # Downhill ghat (lonavala_town -> khopoli_town) yields negative regenerative energy on descent
        bf = bellman_ford(self.graph, "lonavala_town", "khopoli_town", weight_mode="ev_energy")
        self.assertTrue(bf.found)
        self.assertFalse(bf.metadata["negative_cycle"])
        self.assertLess(bf.cost, 0.0, "Expected net regenerative energy recovery on steep downhill")

        j_tbl = build_johnsons_table(self.graph, weight_mode="ev_energy")
        j_res = query_apsp_table(self.graph, j_tbl, "lonavala_town", "khopoli_town")
        self.assertTrue(j_res.found)
        self.assertAlmostEqual(j_res.cost, bf.cost, places=3)

        fw_tbl = build_floyd_warshall_table(self.graph, weight_mode="ev_energy")
        fw_res = query_apsp_table(self.graph, fw_tbl, "lonavala_town", "khopoli_town")
        self.assertAlmostEqual(fw_res.cost, bf.cost, places=3)

    def test_cch_and_crp_fast_recustomization_on_closure(self) -> None:
        # Close the Bor Ghat tunnel on the Expressway -> CCH and CRP must detour cleanly
        closed = {"expy_khopoli_bortun_fwd", "expy_bortun_lonavala_fwd"}
        base_detour = dijkstra(self.graph, "khopoli_expy", "lonavala_expy", closed_edges=closed)
        cch_detour = self.engine.run_single("khopoli_expy", "lonavala_expy", algorithm="cch", closed_edges=closed)
        crp_detour = self.engine.run_single("khopoli_expy", "lonavala_expy", algorithm="crp", closed_edges=closed)
        self.assertTrue(cch_detour.found)
        self.assertTrue(crp_detour.found)
        self.assertAlmostEqual(cch_detour.cost, base_detour.cost, places=2)
        self.assertAlmostEqual(crp_detour.cost, base_detour.cost, places=2)
        self.assertNotIn("bor_tunnel", cch_detour.node_path)
        self.assertNotIn("bor_tunnel", crp_detour.node_path)

    def test_multipath_yens_penalty_plateau_and_all_paths(self) -> None:
        yens = self.engine.compute_multi_paths("khopoli_expy", "shivajinagar", method="yens", max_paths=8)
        self.assertGreaterEqual(len(yens), 5)
        costs = [x["route"].cost for x in yens]
        self.assertEqual(costs, sorted(costs), "Yen's paths must be in non-decreasing cost order")
        for item in yens:
            nodes = item["route"].node_path
            self.assertEqual(len(nodes), len(set(nodes)), "Yen's paths must be loopless")

        penalty = self.engine.compute_multi_paths("khopoli_expy", "shivajinagar", method="penalty", max_paths=4)
        self.assertGreaterEqual(len(penalty), 2)

        plateau = self.engine.compute_multi_paths("khopoli_expy", "shivajinagar", method="plateau", max_paths=4)
        self.assertGreaterEqual(len(plateau), 2)

        all_p = self.engine.compute_multi_paths("panvel", "shivajinagar", method="all", max_paths=15)
        self.assertGreaterEqual(len(all_p), 8)

    def test_hmm_viterbi_map_matching_recovers_noisy_trace(self) -> None:
        # Generate noisy GPS samples along Old NH-48 (khopoli_town -> khandala_ghat -> lonavala_town)
        route = dijkstra(self.graph, "khopoli_town", "lonavala_town", weight_mode="distance")
        # Ensure we use the ghat route by picking points from its geometry
        geom = route.geometry
        rng = random.Random(123)
        noisy_pts = []
        step = max(1, len(geom) // 8)
        for i in range(0, len(geom), step):
            lon, lat = geom[i]
            # Add ~80m Gaussian-like noise
            noisy_pts.append((lat + rng.gauss(0, 0.0006), lon + rng.gauss(0, 0.0006)))

        matched = self.engine.hmm_matcher.match_trace(noisy_pts)
        self.assertEqual(len(matched["matched_points"]), len(noisy_pts))
        self.assertGreater(len(matched["edge_sequence"]), 0)
        self.assertLess(matched["mean_gps_snap_offset_m"], 250.0)

    def test_tdsp_dynamic_reroute_and_gnn_eta(self) -> None:
        off_peak = self.engine.run_single("panvel", "shivajinagar", algorithm="tdsp", departure_hour=2.0, rain_mm_hr=0.0)
        rush_rain = self.engine.run_single("panvel", "shivajinagar", algorithm="tdsp", departure_hour=18.5, rain_mm_hr=25.0)
        self.assertGreater(rush_rain.duration_s, off_peak.duration_s)

        reroute_out = self.engine.reroute(
            current_lat=18.818,
            current_lon=73.323,
            dst="shivajinagar",
            departure_hour=9.5,
            rain_mm_hr=18.0,
            closed_edges={"expy_khopoli_bortun_fwd"},
        )
        self.assertTrue(reroute_out["route"].found)
        self.assertNotIn("bor_tunnel", reroute_out["route"].node_path)

        gnn_eta = self.engine.gnn.predict_route_eta(off_peak.edge_ids, hour_of_day=18.5, rain_mm_hr=25.0)
        self.assertGreater(gnn_eta["gnn_predicted_eta_s"], gnn_eta["free_flow_eta_s"])
        self.assertLess(gnn_eta["eta_low_s"], gnn_eta["eta_high_s"])

    def test_benchmark_all_algorithms(self) -> None:
        bench = self.engine.benchmark_all("panvel", "shivajinagar")
        self.assertGreaterEqual(len(bench["results"]), 15)
        for row in bench["results"]:
            self.assertTrue(row["found"], f"{row['algorithm']} failed in benchmark")
            if row["optimal_match"] is not None:
                self.assertTrue(row["optimal_match"], f"{row['algorithm']} was not optimal")


if __name__ == "__main__":
    unittest.main()
