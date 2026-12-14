"""
Automated AI Engine Tests for Employee Face-Template Synchronization
Covers:
1. Syncing one or more active employee templates into FaceProcessingPipeline
2. Updating changed templates and removing deactivated/deleted templates
3. Empty template responses (200 OK with items=[]) clearing stale cache
4. Filtering out malformed embeddings (wrong dimensions, NaN/Inf, bool, unnormalized) and incompatible models
5. Preserving last valid in-memory templates during temporary backend failures
6. Preserving camera & workstation zone configuration synchronization alongside template sync
"""

import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.client.config_client import BackendConfigClient
from ai_engine.client.persistent_dispatcher import PersistentTelemetryDispatcher
from ai_engine.pipeline.face_pipeline import FaceProcessingPipeline
from ai_engine.service import EdgeIngestionService


def make_unit_vector(dim: int = 512, seed: int = 1) -> list[float]:
    raw = [math.sin(i * 0.23 + seed) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [x / norm for x in raw]


class TestEdgeTemplateSyncAIEngine(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="edge_tpl_sync_")
        self.queue_db = Path(self.temp_dir) / "queue.db"
        self.face_pipeline = FaceProcessingPipeline(template_path=None)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _build_service(self, adapter):
        client = BackendConfigClient(
            base_url="http://mock-backend:8000",
            request_adapter=adapter,
        )
        dispatcher = PersistentTelemetryDispatcher(
            db_path=self.queue_db,
            transport=lambda p: True,
            auto_start=False,
        )
        service = EdgeIngestionService(
            config_client=client,
            dispatcher=dispatcher,
            face_pipeline=self.face_pipeline,
            enable_face_recognition=True,
            enable_frame_server=False,
            enable_heartbeat=False,
        )
        return service, client, dispatcher

    def test_01_sync_multiple_active_templates_updates_and_removes(self):
        """Initial and periodic sync add, update, and remove templates in FaceProcessingPipeline."""
        vec_emp1_v1 = make_unit_vector(seed=1)
        vec_emp2 = make_unit_vector(seed=2)
        vec_emp1_v2 = make_unit_vector(seed=99)

        state = {
            "cameras": [
                {
                    "id": 10,
                    "camera_code": "CAM-TEST-10",
                    "name": "Test Cam",
                    "location_id": 1,
                    "camera_role": "general",
                    "stream_type": "webcam",
                    "is_active": True,
                }
            ],
            "zones": [
                {
                    "id": 20,
                    "zone_code": "Z-20",
                    "name": "Zone 20",
                    "camera_id": 10,
                    "location_id": 1,
                    "polygon_points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
                    "inactivity_threshold_seconds": 300,
                    "is_active": True,
                }
            ],
            "templates": [
                {
                    "template_id": 1,
                    "employee_id": 101,
                    "employee_code": "EMP-101",
                    "location_id": 1,
                    "model_name": "auraface_v1_glintr100",
                    "model_version": "v1",
                    "embedding_dim": 512,
                    "embedding": vec_emp1_v1,
                },
                {
                    "template_id": 2,
                    "employee_id": 102,
                    "employee_code": "EMP-102",
                    "location_id": 1,
                    "model_name": "auraface_v1_glintr100",
                    "model_version": "v1",
                    "embedding_dim": 512,
                    "embedding": vec_emp2,
                },
            ],
        }

        def adapter(method, url, headers=None, json=None):
            if "/api/v1/cameras" in url:
                return {"items": state["cameras"], "total": len(state["cameras"])}
            if "/api/v1/zones" in url:
                return {"items": state["zones"], "total": len(state["zones"])}
            if "/api/v1/face-enrollments/edge-sync" in url:
                return {"items": state["templates"], "total": len(state["templates"])}
            return {}

        service, _, dispatcher = self._build_service(adapter)
        try:
            summary1 = service.sync_configuration()
            self.assertEqual(summary1["cameras_synced"], 1)
            self.assertEqual(summary1["zones_synced"], 1)
            self.assertEqual(summary1["templates_synced"], 2)
            self.assertEqual(self.face_pipeline.enrolled_template_count, 2)

            # Verify cosine match against synced emp 101 and 102
            mid, sim, cls_name = self.face_pipeline.verify_against_templates(
                np.asarray(vec_emp1_v1, dtype=np.float32)
            )
            self.assertEqual(mid, "101")
            self.assertGreaterEqual(sim, 0.99)
            self.assertEqual(cls_name, "recognized")

            # Now update emp 101 vector and remove emp 102
            state["templates"] = [
                {
                    "template_id": 3,
                    "employee_id": 101,
                    "employee_code": "EMP-101",
                    "location_id": 1,
                    "model_name": "auraface_v1_glintr100",
                    "model_version": "v1",
                    "embedding_dim": 512,
                    "embedding": vec_emp1_v2,
                }
            ]
            summary2 = service.sync_configuration()
            self.assertEqual(summary2["templates_synced"], 1)
            self.assertEqual(self.face_pipeline.enrolled_template_count, 1)

            # Old emp 102 should no longer match
            mid_old, _, cls_old = self.face_pipeline.verify_against_templates(
                np.asarray(vec_emp2, dtype=np.float32)
            )
            self.assertNotEqual(mid_old, "102")
            self.assertEqual(cls_old, "unknown")

            # New emp 101 vector should match
            mid_new, sim_new, cls_new = self.face_pipeline.verify_against_templates(
                np.asarray(vec_emp1_v2, dtype=np.float32)
            )
            self.assertEqual(mid_new, "101")
            self.assertGreaterEqual(sim_new, 0.99)
            self.assertEqual(cls_new, "recognized")
        finally:
            dispatcher.close()

    def test_02_empty_response_clears_deactivated_templates(self):
        """Valid empty template response clears active templates when all are deactivated."""
        valid_vec = make_unit_vector(seed=7)
        response_items = [
            {
                "template_id": 1,
                "employee_id": 201,
                "model_name": "auraface_v1_glintr100",
                "model_version": "v1",
                "embedding_dim": 512,
                "embedding": valid_vec,
            }
        ]

        def adapter(method, url, headers=None, json=None):
            if "/api/v1/cameras" in url:
                return {"items": [], "total": 0}
            if "/api/v1/zones" in url:
                return {"items": [], "total": 0}
            if "/api/v1/face-enrollments/edge-sync" in url:
                return {"items": response_items, "total": len(response_items)}
            return {}

        service, _, dispatcher = self._build_service(adapter)
        try:
            service.sync_configuration()
            self.assertEqual(self.face_pipeline.enrolled_template_count, 1)

            # Simulate all templates deactivated on backend
            response_items.clear()
            summary = service.sync_configuration()
            self.assertEqual(summary["templates_synced"], 0)
            self.assertEqual(self.face_pipeline.enrolled_template_count, 0)
        finally:
            dispatcher.close()

    def test_03_rejects_malformed_and_incompatible_templates(self):
        """Malformed dimensions, NaN/Inf, unnormalized, and wrong-model templates are skipped."""
        good_vec = make_unit_vector(seed=21)
        nan_vec = list(good_vec)
        nan_vec[5] = float("nan")
        bool_vec = list(good_vec)
        bool_vec[10] = True
        unnormalized_vec = [x * 3.0 for x in good_vec]

        payload = {
            "items": [
                {
                    "employee_id": 301,
                    "model_name": "auraface_v1_glintr100",
                    "embedding_dim": 512,
                    "embedding": good_vec,
                },
                {
                    "employee_id": 302,
                    "model_name": "auraface_v1_glintr100",
                    "embedding_dim": 511,
                    "embedding": good_vec[:511],
                },
                {
                    "employee_id": 303,
                    "model_name": "auraface_v1_glintr100",
                    "embedding_dim": 512,
                    "embedding": nan_vec,
                },
                {
                    "employee_id": 304,
                    "model_name": "auraface_v1_glintr100",
                    "embedding_dim": 512,
                    "embedding": bool_vec,
                },
                {
                    "employee_id": 305,
                    "model_name": "auraface_v1_glintr100",
                    "embedding_dim": 512,
                    "embedding": unnormalized_vec,
                },
                {
                    "employee_id": 306,
                    "model_name": "incompatible_facenet",
                    "embedding_dim": 512,
                    "embedding": good_vec,
                },
                {
                    "employee_id": 307,
                    "model_name": "auraface_v1_glintr100",
                    "embedding_dim": 512,
                    "is_active": False,
                    "embedding": good_vec,
                },
            ],
            "total": 7,
        }

        client = BackendConfigClient(
            base_url="http://mock-backend:8000",
            request_adapter=lambda m, u, headers=None, json=None: payload,
        )
        templates = client.fetch_face_templates()
        self.assertIsNotNone(templates)
        self.assertEqual(list(templates.keys()), ["301"])

    def test_04_backend_failure_preserves_last_valid_templates(self):
        """Temporary backend outage or malformed envelope does not wipe in-memory templates."""
        good_vec = make_unit_vector(seed=42)
        mode = {"fail": False}

        def adapter(method, url, headers=None, json=None):
            if "/api/v1/face-enrollments/edge-sync" in url:
                if mode["fail"] == "error":
                    raise ConnectionError("Backend unavailable")
                if mode["fail"] == "none":
                    return None
                if mode["fail"] == "bad_envelope":
                    return {"unexpected": "shape"}
                return {
                    "items": [
                        {
                            "employee_id": 401,
                            "model_name": "auraface_v1_glintr100",
                            "embedding_dim": 512,
                            "embedding": good_vec,
                        }
                    ],
                    "total": 1,
                }
            return {"items": [], "total": 0}

        service, _, dispatcher = self._build_service(adapter)
        try:
            service.sync_configuration()
            self.assertEqual(self.face_pipeline.enrolled_template_count, 1)

            for failure_mode in ("error", "none", "bad_envelope"):
                mode["fail"] = failure_mode
                summary = service.sync_configuration()
                self.assertEqual(summary["templates_synced"], 1)
                self.assertEqual(self.face_pipeline.enrolled_template_count, 1)
                mid, sim, cls_name = self.face_pipeline.verify_against_templates(
                    np.asarray(good_vec, dtype=np.float32)
                )
                self.assertEqual(mid, "401")
                self.assertGreaterEqual(sim, 0.99)
                self.assertEqual(cls_name, "recognized")
        finally:
            dispatcher.close()


if __name__ == "__main__":
    unittest.main()
