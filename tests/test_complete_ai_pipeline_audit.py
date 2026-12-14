"""
Phase 5 Verification Suite (AI Engine):
Complete Camera Intelligence AI Pipeline Audit & Repair
Runs in ai_engine/.venv with real YOLO11s, ByteTrack, RetinaFace, AuraFace,
EdgeFrameServer face extraction, cross-image employee recognition,
unknown rejection, heartbeat normalization, and live webcam frame capture checks.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import httpx
import numpy as np
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.client.event_client import BackendEventClient
from ai_engine.client.heartbeat_client import CameraHeartbeatClient
from ai_engine.pipeline.detector import PersonDetector
from ai_engine.pipeline.face_pipeline import RETINAFACE_AVAILABLE, FaceProcessingPipeline
from ai_engine.pipeline.pipeline_worker import LivePipelineWorker
from ai_engine.stream.camera_config import CameraStatus, StreamHealth
from ai_engine.stream.edge_frame_server import create_edge_frame_app
from ai_engine.stream.frame_buffer import FrameItem
from ai_engine.stream.stream_manager import CameraStreamManager


DATASET_DIR = PROJECT_ROOT / "ai_engine" / "datasets" / "face_recognition"
PERSON_IMG_A = DATASET_DIR / "verification" / "unknown" / "unknown_02.jpg"
PERSON_IMG_B = DATASET_DIR / "verification" / "unknown" / "unknown_04.jpg"
EMP1_ENROLL_IMG = DATASET_DIR / "employee_001" / "face_01.jpg"
EMP1_VERIFY_IMG = DATASET_DIR / "employee_001" / "face_02.jpg"
EMP2_OTHER_IMG = DATASET_DIR / "employee_002" / "face_01.jpg"
EMP3_OTHER_IMG = DATASET_DIR / "employee_003" / "face_01.jpg"


class TestCompleteAIPipelineAudit(unittest.TestCase):
    detector: PersonDetector
    face_pipeline: FaceProcessingPipeline

    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = PersonDetector(conf_threshold=0.35)
        cls.face_pipeline = FaceProcessingPipeline()

    def test_01_yolo_detects_people_in_real_frames(self) -> None:
        for img_path in (PERSON_IMG_A, PERSON_IMG_B):
            frame = cv2.imread(str(img_path))
            self.assertIsNotNone(frame, f"Missing dataset image: {img_path}")
            persons = self.detector.detect_and_track(frame, persist=False, camera_id=9001)
            self.assertGreaterEqual(len(persons), 1, f"YOLO detected 0 persons in {img_path.name}")
            h, w = frame.shape[:2]
            for p in persons:
                self.assertGreaterEqual(p.confidence, 0.35)
                self.assertGreaterEqual(p.x1, 0.0)
                self.assertGreaterEqual(p.y1, 0.0)
                self.assertLessEqual(p.x2, float(w) + 1.0)
                self.assertLessEqual(p.y2, float(h) + 1.0)
                self.assertGreater(p.width, 20.0)
                self.assertGreater(p.height, 20.0)

    def test_02_bytetrack_stability_and_per_camera_isolation(self) -> None:
        frame_a = cv2.imread(str(PERSON_IMG_A))
        frame_b = cv2.imread(str(PERSON_IMG_B))
        self.assertIsNotNone(frame_a)
        self.assertIsNotNone(frame_b)

        cam_a = 101
        cam_b = 202
        self.detector.reset_camera_tracker(cam_a)
        self.detector.reset_camera_tracker(cam_b)

        tids_a = []
        for dx in (0, 2, 4):
            shifted = np.roll(frame_a, dx, axis=1)
            res = self.detector.detect_and_track(shifted, persist=True, camera_id=cam_a)
            self.assertGreaterEqual(len(res), 1)
            tids_a.append(res[0].tracker_id)
        self.assertTrue(all(t is not None for t in tids_a))
        self.assertEqual(len(set(tids_a)), 1, f"Camera A track ID drifted: {tids_a}")

        # Interleave Camera B on the same shared detector instance
        res_b = self.detector.detect_and_track(frame_b, persist=True, camera_id=cam_b)
        self.assertGreaterEqual(len(res_b), 1)
        self.assertIsNotNone(res_b[0].tracker_id)

        # Resume Camera A and confirm its tracker state was preserved independently
        res_a_after = self.detector.detect_and_track(
            np.roll(frame_a, 6, axis=1), persist=True, camera_id=cam_a
        )
        self.assertGreaterEqual(len(res_a_after), 1)
        self.assertEqual(res_a_after[0].tracker_id, tids_a[0])

    def test_03_retinaface_detects_faces_and_5_landmarks(self) -> None:
        self.assertTrue(RETINAFACE_AVAILABLE)
        self.assertIsNotNone(self.face_pipeline.retinaface_model)
        self.assertIsNotNone(self.face_pipeline.auraface_session)

        for img_path in (EMP1_ENROLL_IMG, EMP1_VERIFY_IMG, PERSON_IMG_A):
            img = cv2.imread(str(img_path))
            self.assertIsNotNone(img)
            box, landmarks, score = self.face_pipeline.detect_face_and_landmarks(img)
            self.assertIsNotNone(box, f"No face box detected in {img_path.name}")
            self.assertIsNotNone(landmarks, f"No landmarks detected in {img_path.name}")
            self.assertEqual(len(landmarks), 5)
            self.assertGreater(score, 0.7)

        blank = np.zeros((240, 240, 3), dtype=np.uint8)
        box, landmarks, score = self.face_pipeline.detect_face_and_landmarks(blank)
        self.assertIsNone(box)
        self.assertIsNone(landmarks)
        self.assertEqual(score, 0.0)

    def test_04_aurface_512d_l2_normalized_embeddings(self) -> None:
        for img_path in (EMP1_ENROLL_IMG, EMP1_VERIFY_IMG, EMP2_OTHER_IMG):
            img = cv2.imread(str(img_path))
            _, landmarks, _ = self.face_pipeline.detect_face_and_landmarks(img)
            aligned = self.face_pipeline.align_face_112x112(img, landmarks)
            self.assertIsNotNone(aligned)
            self.assertEqual(aligned.shape, (112, 112, 3))
            emb = self.face_pipeline.extract_embedding_512d(aligned)
            self.assertIsNotNone(emb)
            self.assertEqual(emb.shape, (512,))
            self.assertTrue(np.all(np.isfinite(emb)))
            norm = float(np.linalg.norm(emb))
            self.assertAlmostEqual(norm, 1.0, delta=1e-3)

    def test_05_edge_extract_endpoint_and_cross_image_recognition(self) -> None:
        edge_sm = CameraStreamManager()
        edge_app = create_edge_frame_app(stream_manager=edge_sm, face_pipeline=self.face_pipeline)
        client = TestClient(edge_app)

        try:
            # Blank non-face portrait must return 422
            blank = np.zeros((200, 200, 3), dtype=np.uint8)
            ok_enc, blank_buf = cv2.imencode(".jpg", blank)
            self.assertTrue(ok_enc)
            bad = client.post(
                "/internal/face/extract-embedding",
                content=blank_buf.tobytes(),
                headers={"Content-Type": "image/jpeg"},
            )
            self.assertEqual(bad.status_code, 422)

            # Enroll employee_001 from face_01.jpg via Edge extraction endpoint
            resp = client.post(
                "/internal/face/extract-embedding",
                content=EMP1_ENROLL_IMG.read_bytes(),
                headers={"Content-Type": "image/jpeg"},
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            payload = resp.json()
            self.assertEqual(payload["embedding_dim"], 512)
            self.assertEqual(payload["model_name"], "auraface_v1_glintr100")
            self.assertGreater(payload["quality_score"], 0.9)

            enrolled_vec = np.array(payload["embedding"], dtype=np.float32)
            self.assertAlmostEqual(float(np.linalg.norm(enrolled_vec)), 1.0, delta=1e-3)
            self.face_pipeline.set_enrolled_templates({"1001": enrolled_vec})

            # Separate image face_02.jpg of same employee must match
            verify_img = cv2.imread(str(EMP1_VERIFY_IMG))
            res_same = self.face_pipeline.process_person_crop(verify_img)
            self.assertTrue(res_same.face_detected)
            self.assertEqual(res_same.classification, "recognized")
            self.assertEqual(res_same.matched_employee_id, "1001")
            self.assertGreaterEqual(res_same.max_similarity, 0.60)

            # Different individuals must be classified as unknown (never recognized as emp 1001)
            for unk_path in (EMP2_OTHER_IMG, EMP3_OTHER_IMG, PERSON_IMG_A):
                unk_img = cv2.imread(str(unk_path))
                res_unk = self.face_pipeline.process_person_crop(unk_img)
                self.assertTrue(res_unk.face_detected)
                self.assertEqual(res_unk.classification, "unknown", f"False positive on {unk_path.name}")
                self.assertLess(res_unk.max_similarity, 0.45)
        finally:
            self.face_pipeline.set_enrolled_templates({})

    def test_06_heartbeat_stopped_normalization(self) -> None:
        sent_statuses: list[str] = []

        def fake_post(url, json=None, headers=None, timeout=None):
            if json and "connection_status" in json:
                sent_statuses.append(json["connection_status"])
            elif json and "items" in json:
                for item in json["items"]:
                    sent_statuses.append(item["connection_status"])

            class DummyResp:
                status_code = 200
                text = "ok"

            return DummyResp()

        hb = CameraHeartbeatClient(backend_url="http://127.0.0.1:8000", auth_token="dummy")
        with patch("ai_engine.client.heartbeat_client.requests.post", side_effect=fake_post):
            hb._send_single_heartbeat(camera_id=1, status_str="stopped")
            health = StreamHealth(camera_id=2, camera_code="CAM-TEST-2", status=CameraStatus.STOPPED)
            hb.send_batch_heartbeat([health])

        self.assertEqual(sent_statuses, ["offline", "offline"])

    def test_07_live_pipeline_worker_frame_dimensions_and_live_webcam(self) -> None:
        captured: list[dict] = []
        event_client = BackendEventClient(transport=lambda d: (captured.append(d), True)[1])
        sm = CameraStreamManager()
        worker = LivePipelineWorker(
            stream_manager=sm,
            detector=self.detector,
            face_pipeline=self.face_pipeline,
            event_client=event_client,
            enable_face_recognition=True,
        )
        frame = cv2.imread(str(PERSON_IMG_A))
        fi = FrameItem(
            camera_id=77,
            camera_code="CAM-META",
            frame=frame,
            timestamp=1000.0,
            frame_id=1,
            location_id=1,
        )
        events = worker.process_frame(fi)
        self.assertGreaterEqual(len(events), 1)
        self.assertEqual(events[0].event_type, "unknown_person")
        self.assertIsNone(events[0].employee_id)
        meta = events[0].metadata_json
        self.assertEqual(meta["frame_width"], frame.shape[1])
        self.assertEqual(meta["frame_height"], frame.shape[0])
        self.assertIn("bbox", meta)

        # Verify live webcam stream health and snapshot from running Edge Frame Server (port 8001)
        health = httpx.get("http://127.0.0.1:8001/internal/health", timeout=3.0)
        self.assertEqual(health.status_code, 200)
        h_json = health.json()
        self.assertEqual(h_json["status"], "healthy")
        self.assertGreaterEqual(h_json["online_count"], 1)

        snap = httpx.get("http://127.0.0.1:8001/internal/cameras/1/snapshot", timeout=3.0)
        self.assertEqual(snap.status_code, 200)
        self.assertGreater(len(snap.content), 5000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
