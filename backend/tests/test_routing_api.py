"""Integration tests for FastAPI routing, all-paths, benchmark, HMM map-matching, reroute, and GNN traffic endpoints."""

from __future__ import annotations

import asyncio
import unittest

import httpx

from app.main import app


class TestRoutingAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.transport = httpx.ASGITransport(app=app)

    def _req(self, method: str, path: str, json_body: dict | None = None) -> httpx.Response:
        async def run():
            async with httpx.AsyncClient(transport=self.transport, base_url="http://test") as client:
                return await client.request(method, path, json=json_body)

        return asyncio.run(run())

    def test_network_and_all_endpoints(self) -> None:
        r_net = self._req("GET", "/api/v1/routing/network")
        self.assertEqual(r_net.status_code, 200)
        net = r_net.json()
        self.assertGreaterEqual(len(net["nodes"]), 40)
        self.assertGreaterEqual(len(net["edges"]), 100)
        self.assertGreaterEqual(len(net["algorithms"]), 18)

        # Solve using Contraction Hierarchies
        r_ch = self._req(
            "POST",
            "/api/v1/routing/solve",
            {"src": "panvel", "dst": "shivajinagar", "algorithm": "contraction_hierarchies"},
        )
        self.assertEqual(r_ch.status_code, 200)
        self.assertTrue(r_ch.json()["found"])
        self.assertGreater(len(r_ch.json()["instructions"]), 2)

        # All possible paths
        r_all = self._req(
            "POST",
            "/api/v1/routing/all-paths",
            {"src": "khopoli_expy", "dst": "shivajinagar", "method": "all", "max_paths": 12},
        )
        self.assertEqual(r_all.status_code, 200)
        self.assertGreaterEqual(r_all.json()["total_found"], 5)

        # Benchmark all 15 algorithms
        r_bench = self._req(
            "POST",
            "/api/v1/routing/benchmark",
            {"src": "panvel", "dst": "shivajinagar"},
        )
        self.assertEqual(r_bench.status_code, 200)
        self.assertGreaterEqual(len(r_bench.json()["results"]), 15)

        # HMM Viterbi map matching
        r_mm = self._req(
            "POST",
            "/api/v1/routing/map-match",
            {"points": [[18.790, 73.344], [18.760, 73.374], [18.749, 73.406]]},
        )
        self.assertEqual(r_mm.status_code, 200)
        self.assertGreater(len(r_mm.json()["edge_sequence"]), 0)

        # Dynamic TDSP reroute with closure
        r_rr = self._req(
            "POST",
            "/api/v1/routing/reroute",
            {
                "current_lat": 18.818,
                "current_lon": 73.321,
                "dst": "shivajinagar",
                "departure_hour": 18.5,
                "rain_mm_hr": 20.0,
                "closed_edges": ["expy_khopoli_bortun_fwd"],
            },
        )
        self.assertEqual(r_rr.status_code, 200)
        self.assertTrue(r_rr.json()["route"]["found"])
        self.assertNotIn("bor_tunnel", r_rr.json()["route"]["node_path"])

        # GNN Traffic
        r_gnn = self._req("GET", "/api/v1/routing/gnn-traffic?hour=18.5&rain_mm_hr=20")
        self.assertEqual(r_gnn.status_code, 200)
        self.assertIn("segments", r_gnn.json())

        # Single-point road snap for real-time GPS
        r_snap = self._req("GET", "/api/v1/routing/snap?lat=18.758&lon=73.375")
        self.assertEqual(r_snap.status_code, 200)
        self.assertIn("node_id", r_snap.json())
        self.assertIn("road_name", r_snap.json())

        # Typable geocode search
        r_geo = self._req("GET", "/api/v1/routing/geocode?q=Khandala")
        self.assertEqual(r_geo.status_code, 200)
        self.assertGreater(len(r_geo.json()["results"]), 0)

        # Verify newly seeded high-risk highway & ghat zones exist via seed_if_empty
        from app.models import SessionLocal, init_db
        from app.seed import seed_if_empty

        async def ensure_seed():
            await init_db()
            async with SessionLocal() as db:
                await seed_if_empty(db)

        asyncio.run(ensure_seed())
        r_haz = self._req("GET", "/api/v1/hazards")
        self.assertEqual(r_haz.status_code, 200)
        titles = {h["title"] for h in r_haz.json()}
        self.assertEqual(len(titles), 381)
        for expected in [
            "Goraguntepalya Junction",
            "Sakleshpur - Gundya Section",
            "Bor Ghat (Khandala - Lonavala Section)",
            "Thoppur Ghat Section",
            "Gachibowli & Nanakramguda Interchange",
            "Thamarassery Churam (Lakkidi Ghat)",
            "Narol - Naroda Stretch",
            "Rasulgarh Square & Khandagiri Square",
            "Dewas Naka & Rau Circle",
            "Khanapara & Jalukbari Junction",
            "Transport Chowk & Sector 26 Stretch",
            "Dasarahalli & Bagalgunte Stretch",
            "Panikoili & Keonjhar Bypass",
            "Banaswadi & Ramamurthy Nagar Flyover",
            "Khambatki Ghat Section",
            "Kallar - Coonoor Ghat (14 Hairpin Bends)",
            "Alipiri - Tirumala Up & Down Ghat Roads",
            "Ramban - Banihal - Nashri Tunnel Stretch",
            "Keshkal Ghat (12 Hairpin Bends)",
            "Peenya Industrial Phase 1-4 & Laggere Bridge",
            "Kumbharli Ghat Section",
            "Aliyar & Valparai Ghat (40 Hairpin Bends)",
            "Nadukani Ghat Section",
            "Jalori Pass Ghat Section",
            "Geyzing & Pelling Ghat Stretch",
            "Ambikapur & Jashpur Ghat Stretch",
            "Madavara Exhibition Centre & Nelamangala Stretch",
            "Wai & Pasarni Ghat Stretch",
            "Poonamallee Bypass & Sriperumbudur Toll",
            "Adimali & Munnar Ghat Stretch",
            "Gangtok & Nathula Approach Stretch",
            "Rishabhdeo & Kherwara Stretch",
            "Kondagaon & Baderajpur Stretch",
            "Gaurikund & Sonprayag Slope Stretch",
            "Kotropi & Thalot Slope Stretch",
            "Sela Pass & Jang Slope Stretch",
            "Meppadi & Chooralmala Slope Stretch",
            "Poladpur & Taliye Hill Stretch",
            "Deomali & Pottangi Hill Stretch",
        ]:
            self.assertIn(expected, titles)

        # AI Road Risk Detector endpoints
        r_risk_ghat = self._req(
            "POST",
            "/api/v1/risk/predict",
            {
                "lat": 18.7661,
                "lon": 73.353254,
                "speed_kmh": 82.0,
                "weather": "Heavy Rain",
                "visibility_m": 180.0,
                "is_night": 1,
                "curvature_deg": 48.0,
            },
        )
        self.assertEqual(r_risk_ghat.status_code, 200)
        d_ghat = r_risk_ghat.json()
        self.assertEqual(d_ghat["risk_tier"], "HIGH")
        self.assertGreaterEqual(d_ghat["risk_score"], 0.70)

        # Weather-Hazard Coupling: Landslide Zone + Rain enforces >= 0.80 even at low speed
        r_risk_slide = self._req(
            "POST",
            "/predict-risk",
            {
                "lat": 30.631706,
                "lon": 78.998662,
                "speed_kmh": 20.0,
                "weather": "Rain",
                "visibility_m": 600.0,
                "is_night": 0,
                "curvature_deg": 10.0,
            },
        )
        self.assertEqual(r_risk_slide.status_code, 200)
        d_slide = r_risk_slide.json()
        self.assertGreaterEqual(d_slide["risk_score"], 0.80)
        self.assertEqual(d_slide["risk_tier"], "HIGH")

        # Route-level AI risk scoring
        r_route_risk = self._req(
            "POST",
            "/api/v1/risk/route",
            {
                "geometry": [[73.33, 18.81], [73.368, 18.765], [73.41, 18.74]],
                "speed_kmh": 70.0,
                "weather": "Heavy Rain",
                "visibility_m": 220.0,
                "is_night": 1,
            },
        )
        self.assertEqual(r_route_risk.status_code, 200)
        self.assertGreater(r_route_risk.json()["sampled_waypoints"], 1)
        self.assertIn(r_route_risk.json()["overall_tier"], ("MODERATE", "HIGH"))


if __name__ == "__main__":
    unittest.main()
