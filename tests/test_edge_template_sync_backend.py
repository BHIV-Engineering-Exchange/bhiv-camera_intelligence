"""
Automated Backend Verification Tests for Edge Employee Face-Template Synchronization
Tests GET /api/v1/face-enrollments/edge-sync via FastAPI TestClient and PostgreSQL:
1. Unauthenticated access rejected (401/403)
2. Viewer role rejected (403 Forbidden)
3. Operator / Super Admin authenticated sync returns active enrolled templates only
4. Location RBAC scoping enforced for non-super_admin operators
5. Inactive templates, non-template samples, inactive employees, and non-enrolled employees excluded
6. Empty result response (total=0, items=[]) handled cleanly
7. Primary template switch (/set-primary) updates synced vector
8. Public face-enrollment metadata endpoints still omit raw embedding vectors
"""

import math
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SERVER_ROOT = PROJECT_ROOT / "server"
for _p in (str(PROJECT_ROOT), str(SERVER_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi.testclient import TestClient

from app.main import app
from tests.isolated_test_db import (
    TEST_DB_NAME,
    cleanup_test_face_enrollment_records,
    get_isolated_test_session,
    override_app_db,
    restore_app_db,
)
from app.models.user import User, user_locations
from app.models.location import Location
from app.models.employee import Employee
from app.models.employee_face_embedding import EmployeeFaceEmbedding
from app.core.security import get_password_hash, create_access_token


def make_unit_vector(dim: int = 512, seed: int = 1) -> list[float]:
    raw = [math.sin(i * 0.19 + seed) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [x / norm for x in raw]


class TestEdgeTemplateSyncBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = get_isolated_test_session()
        override_app_db(app)
        cls.client = TestClient(app)

        cls.loc_a = Location(
            name="Edge Sync Test Alpha",
            address="101 Edge Way",
            timezone="UTC",
            is_active=True,
        )
        cls.loc_b = Location(
            name="Edge Sync Test Beta",
            address="202 Edge Way",
            timezone="UTC",
            is_active=True,
        )
        cls.db.add_all([cls.loc_a, cls.loc_b])
        cls.db.commit()
        cls.db.refresh(cls.loc_a)
        cls.db.refresh(cls.loc_b)

        pw_hash = get_password_hash("EdgeTestPass123!")
        cls.super_admin = User(
            email="edge.sync.super@test.internal",
            full_name="Edge Sync Super Admin",
            password_hash=pw_hash,
            system_role="super_admin",
            is_active=True,
        )
        cls.operator_a = User(
            email="edge.sync.op@test.internal",
            full_name="Edge Sync Operator A",
            password_hash=pw_hash,
            system_role="operator",
            is_active=True,
        )
        cls.viewer_a = User(
            email="edge.sync.viewer@test.internal",
            full_name="Edge Sync Viewer A",
            password_hash=pw_hash,
            system_role="viewer",
            is_active=True,
        )
        cls.db.add_all([cls.super_admin, cls.operator_a, cls.viewer_a])
        cls.db.commit()
        for u in (cls.super_admin, cls.operator_a, cls.viewer_a):
            cls.db.refresh(u)

        cls.db.execute(
            user_locations.insert().values(
                user_id=cls.operator_a.id,
                location_id=cls.loc_a.id,
            )
        )
        cls.db.execute(
            user_locations.insert().values(
                user_id=cls.viewer_a.id,
                location_id=cls.loc_a.id,
            )
        )
        cls.db.commit()

        cls.token_super, _, _ = create_access_token(subject=str(cls.super_admin.id))
        cls.token_op_a, _, _ = create_access_token(subject=str(cls.operator_a.id))
        cls.token_viewer_a, _, _ = create_access_token(subject=str(cls.viewer_a.id))

        cls.emp_a1 = Employee(
            employee_code="EDGE-SYNC-A1",
            full_name="Edge Active One",
            location_id=cls.loc_a.id,
            enrollment_status="enrolled",
            is_active=True,
        )
        cls.emp_a2_inactive = Employee(
            employee_code="EDGE-SYNC-A2",
            full_name="Edge Inactive Emp",
            location_id=cls.loc_a.id,
            enrollment_status="enrolled",
            is_active=False,
        )
        cls.emp_a3_needs_re = Employee(
            employee_code="EDGE-SYNC-A3",
            full_name="Edge ReEnroll Emp",
            location_id=cls.loc_a.id,
            enrollment_status="needs_re_enroll",
            is_active=True,
        )
        cls.emp_b1 = Employee(
            employee_code="EDGE-SYNC-B1",
            full_name="Edge Beta One",
            location_id=cls.loc_b.id,
            enrollment_status="enrolled",
            is_active=True,
        )
        cls.db.add_all([cls.emp_a1, cls.emp_a2_inactive, cls.emp_a3_needs_re, cls.emp_b1])
        cls.db.commit()
        for e in (cls.emp_a1, cls.emp_a2_inactive, cls.emp_a3_needs_re, cls.emp_b1):
            cls.db.refresh(e)

        cls.vec_a1_primary = make_unit_vector(seed=11)
        cls.vec_a1_sample = make_unit_vector(seed=12)
        cls.vec_a1_inactive = make_unit_vector(seed=13)
        cls.vec_a2 = make_unit_vector(seed=14)
        cls.vec_a3 = make_unit_vector(seed=15)
        cls.vec_b1 = make_unit_vector(seed=16)

        cls.emb_a1_primary = EmployeeFaceEmbedding(
            employee_id=cls.emp_a1.id,
            embedding=cls.vec_a1_primary,
            is_template=True,
            is_active=True,
            model_name="auraface_v1_glintr100",
            model_version="v1",
        )
        cls.emb_a1_sample = EmployeeFaceEmbedding(
            employee_id=cls.emp_a1.id,
            embedding=cls.vec_a1_sample,
            is_template=False,
            is_active=True,
            model_name="auraface_v1_glintr100",
            model_version="v1",
        )
        cls.emb_a1_inactive = EmployeeFaceEmbedding(
            employee_id=cls.emp_a1.id,
            embedding=cls.vec_a1_inactive,
            is_template=True,
            is_active=False,
            model_name="auraface_v1_glintr100",
            model_version="v1",
        )
        cls.emb_a2_inactive_emp = EmployeeFaceEmbedding(
            employee_id=cls.emp_a2_inactive.id,
            embedding=cls.vec_a2,
            is_template=True,
            is_active=True,
            model_name="auraface_v1_glintr100",
            model_version="v1",
        )
        cls.emb_a3_re_emp = EmployeeFaceEmbedding(
            employee_id=cls.emp_a3_needs_re.id,
            embedding=cls.vec_a3,
            is_template=True,
            is_active=True,
            model_name="auraface_v1_glintr100",
            model_version="v1",
        )
        cls.emb_b1 = EmployeeFaceEmbedding(
            employee_id=cls.emp_b1.id,
            embedding=cls.vec_b1,
            is_template=True,
            is_active=True,
            model_name="auraface_v1_glintr100",
            model_version="v1",
        )
        cls.db.add_all([
            cls.emb_a1_primary,
            cls.emb_a1_sample,
            cls.emb_a1_inactive,
            cls.emb_a2_inactive_emp,
            cls.emb_a3_re_emp,
            cls.emb_b1,
        ])
        cls.db.commit()
        for emb in (
            cls.emb_a1_primary,
            cls.emb_a1_sample,
            cls.emb_a1_inactive,
            cls.emb_a2_inactive_emp,
            cls.emb_a3_re_emp,
            cls.emb_b1,
        ):
            cls.db.refresh(emb)

    @classmethod
    def tearDownClass(cls):
        try:
            emp_ids = [cls.emp_a1.id, cls.emp_a2_inactive.id, cls.emp_a3_needs_re.id, cls.emp_b1.id]
            user_ids = [cls.super_admin.id, cls.operator_a.id, cls.viewer_a.id]
            cleanup_test_face_enrollment_records(
                cls.db,
                employee_ids=emp_ids,
                user_ids=user_ids,
                location_ids=[cls.loc_a.id, cls.loc_b.id],
            )
        finally:
            restore_app_db(app)
            cls.db.close()

    def test_01_authentication_and_role_enforcement(self):
        """Unauthenticated and viewer requests cannot pull raw biometric templates."""
        self.assertEqual(self.db.get_bind().url.database, TEST_DB_NAME)
        r_unauth = self.client.get("/api/v1/face-enrollments/edge-sync")
        self.assertIn(r_unauth.status_code, (401, 403))

        r_viewer = self.client.get(
            "/api/v1/face-enrollments/edge-sync",
            headers={"Authorization": f"Bearer {self.token_viewer_a}"},
        )
        self.assertEqual(r_viewer.status_code, 403)

    def test_02_operator_scoped_sync_excludes_inactive_and_other_locations(self):
        """Operator receives only active enrolled templates from authorized location."""
        resp = self.client.get(
            "/api/v1/face-enrollments/edge-sync",
            headers={"Authorization": f"Bearer {self.token_op_a}"},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["total"], 1)
        self.assertEqual(len(body["items"]), 1)

        item = body["items"][0]
        self.assertEqual(item["employee_id"], self.emp_a1.id)
        self.assertEqual(item["template_id"], self.emb_a1_primary.id)
        self.assertEqual(item["model_name"], "auraface_v1_glintr100")
        self.assertEqual(item["embedding_dim"], 512)
        self.assertEqual(len(item["embedding"]), 512)
        self.assertAlmostEqual(item["embedding"][0], self.vec_a1_primary[0], places=6)

        # Cross-location request denied for operator A
        r_cross = self.client.get(
            f"/api/v1/face-enrollments/edge-sync?location_id={self.loc_b.id}",
            headers={"Authorization": f"Bearer {self.token_op_a}"},
        )
        self.assertEqual(r_cross.status_code, 403)

    def test_03_super_admin_sync_and_empty_model_filter(self):
        """Super admin sees active enrolled employees across locations; unknown model returns empty."""
        resp = self.client.get(
            "/api/v1/face-enrollments/edge-sync",
            headers={"Authorization": f"Bearer {self.token_super}"},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        returned_emp_ids = {item["employee_id"] for item in body["items"]}
        self.assertIn(self.emp_a1.id, returned_emp_ids)
        self.assertIn(self.emp_b1.id, returned_emp_ids)
        self.assertNotIn(self.emp_a2_inactive.id, returned_emp_ids)
        self.assertNotIn(self.emp_a3_needs_re.id, returned_emp_ids)

        # Incompatible model filter returns clean empty response
        r_empty = self.client.get(
            "/api/v1/face-enrollments/edge-sync?model_name=nonexistent_model",
            headers={"Authorization": f"Bearer {self.token_super}"},
        )
        self.assertEqual(r_empty.status_code, 200)
        empty_body = r_empty.json()
        self.assertEqual(empty_body["total"], 0)
        self.assertEqual(empty_body["items"], [])

    def test_04_public_enrollment_endpoints_remain_sanitized(self):
        """Public metadata endpoints still never expose raw embedding vectors."""
        r_list = self.client.get(
            f"/api/v1/employees/{self.emp_a1.id}/face-enrollments",
            headers={"Authorization": f"Bearer {self.token_viewer_a}"},
        )
        self.assertEqual(r_list.status_code, 200)
        for item in r_list.json():
            self.assertNotIn("embedding", item)

        r_detail = self.client.get(
            f"/api/v1/face-enrollments/{self.emb_a1_primary.id}",
            headers={"Authorization": f"Bearer {self.token_viewer_a}"},
        )
        self.assertEqual(r_detail.status_code, 200)
        self.assertNotIn("embedding", r_detail.json())

    def test_05_deactivation_and_reactivation_updates_edge_sync(self):
        """Deactivating a primary template removes it from edge-sync; promoting restores it."""
        # Deactivate emp_b1's template
        r_del = self.client.delete(
            f"/api/v1/face-enrollments/{self.emb_b1.id}",
            headers={"Authorization": f"Bearer {self.token_super}"},
        )
        self.assertEqual(r_del.status_code, 200)

        r_sync_after_del = self.client.get(
            f"/api/v1/face-enrollments/edge-sync?location_id={self.loc_b.id}",
            headers={"Authorization": f"Bearer {self.token_super}"},
        )
        self.assertEqual(r_sync_after_del.status_code, 200)
        self.assertEqual(r_sync_after_del.json()["total"], 0)
        self.assertEqual(r_sync_after_del.json()["items"], [])

        # Promote emp_b1's template back to primary
        r_primary = self.client.post(
            f"/api/v1/face-enrollments/{self.emb_b1.id}/set-primary",
            headers={"Authorization": f"Bearer {self.token_super}"},
        )
        self.assertEqual(r_primary.status_code, 200)

        r_sync_after_restore = self.client.get(
            f"/api/v1/face-enrollments/edge-sync?location_id={self.loc_b.id}",
            headers={"Authorization": f"Bearer {self.token_super}"},
        )
        self.assertEqual(r_sync_after_restore.status_code, 200)
        self.assertEqual(r_sync_after_restore.json()["total"], 1)
        self.assertEqual(r_sync_after_restore.json()["items"][0]["employee_id"], self.emp_b1.id)


if __name__ == "__main__":
    unittest.main()
