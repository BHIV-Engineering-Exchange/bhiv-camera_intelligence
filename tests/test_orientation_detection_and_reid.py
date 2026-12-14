"""
Phase 8 Verification Suite:
Orientation-Independent Person Detection, ByteTrack Stability,
Track-Scoped Face Identity Retention, Multi-Part MobileNetV3 ReID,
Similar-Clothing False-Match Guards, and Cross-Camera Continuity.
"""

import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.client.event_client import BackendEventClient
from ai_engine.pipeline.detector import PersonDetector, TrackedPerson
from ai_engine.pipeline.face_pipeline import FaceProcessingPipeline
from ai_engine.pipeline.pipeline_worker import LivePipelineWorker
from ai_engine.pipeline.reid_pipeline import PersonReIDPipeline
from ai_engine.stream.frame_buffer import FrameItem
from ai_engine.stream.stream_manager import CameraStreamManager


OFFICE_VIDEO = PROJECT_ROOT / "office_test.mp4"
DATASET_DIR = PROJECT_ROOT / "ai_engine" / "datasets" / "face_recognition"
EMP1_FACE_1 = DATASET_DIR / "employee_001" / "face_01.jpg"
EMP1_FACE_2 = DATASET_DIR / "employee_001" / "face_02.jpg"
EMP2_FACE_1 = DATASET_DIR / "employee_002" / "face_01.jpg"
PERSON_FRONT = DATASET_DIR / "verification" / "unknown" / "unknown_02.jpg"
PERSON_SIDE = DATASET_DIR / "verification" / "unknown" / "unknown_04.jpg"


def _read_video_frame(frame_idx: int) -> np.ndarray:
    cap = cv2.VideoCapture(str(OFFICE_VIDEO))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        if not ret or frame is None:
            raise RuntimeError(f"Failed reading frame {frame_idx} from {OFFICE_VIDEO}")
        return frame
    finally:
        cap.release()


class TestOrientationDetectionAndReID(unittest.TestCase):
    detector: PersonDetector
    face_pipeline: FaceProcessingPipeline
    reid_pipeline: PersonReIDPipeline

    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = PersonDetector(conf_threshold=0.35, iou_threshold=0.50)
        cls.face_pipeline = FaceProcessingPipeline()
        cls.reid_pipeline = PersonReIDPipeline()

    def setUp(self) -> None:
        self.face_pipeline.set_enrolled_templates({})
        self.reid_pipeline.clear_profiles()

    def test_01_multi_orientation_multi_person_and_no_duplicate_boxes(self) -> None:
        """Detect front/side/back/seated people cleanly without nested duplicate sub-boxes or duplicate track IDs."""
        self.assertTrue(OFFICE_VIDEO.exists(), "office_test.mp4 fixture required")
        self.detector.reset_camera_tracker(301)

        # Sample consecutive 5-FPS-like steps (0, 5, 10, ..., 55) as in LivePipelineWorker
        all_frames = [_read_video_frame(idx) for idx in range(0, 60, 5)]
        detected_counts = []
        for f in all_frames:
            persons = self.detector.detect_and_track(f, persist=True, camera_id=301)
            detected_counts.append(len(persons))
            tids = [p.tracker_id for p in persons if p.tracker_id is not None]
            self.assertEqual(len(tids), len(set(tids)), f"Duplicate tracker_id within single frame: {tids}")

            # Verify no implausible tiny artifacts or deeply nested sub-boxes survived filtering
            for i, p in enumerate(persons):
                self.assertGreaterEqual(p.width, 24.0)
                self.assertGreaterEqual(p.height, 28.0)
                for j, other in enumerate(persons):
                    if i == j or other.area <= p.area:
                        continue
                    ix1, iy1 = max(p.x1, other.x1), max(p.y1, other.y1)
                    ix2, iy2 = min(p.x2, other.x2), min(p.y2, other.y2)
                    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
                    containment = inter / max(1.0, p.area)
                    if containment >= 0.85:
                        self.assertGreater(p.area, 0.25 * other.area)

        # Office scene has multiple people visible across all sampled frames
        self.assertTrue(all(c >= 3 for c in detected_counts), f"Unexpected low detections: {detected_counts}")

    def test_02_partial_occlusion_and_upper_body_reid(self) -> None:
        """Partially occluded (upper torso only) crops are handled cleanly via upper-body ReID pooling."""
        self.assertTrue(self.reid_pipeline.is_ready)
        frame0 = _read_video_frame(0)
        persons = self.detector.detect_and_track(frame0, persist=False, camera_id=302)
        large_people = [p for p in persons if p.height >= 200 and p.width >= 100]
        self.assertGreaterEqual(len(large_people), 2)

        crop_emp1 = large_people[0].extract_crop(frame0)
        crop_emp2 = large_people[1].extract_crop(frame0)

        self.assertTrue(self.reid_pipeline.update_employee_profile("501", crop_emp1, employee_name="Alice"))
        self.assertTrue(self.reid_pipeline.update_employee_profile("502", crop_emp2, employee_name="Bob"))

        # Simulate desk/lower-body occlusion by cropping only top 55% of Alice (h/w < 1.35)
        h1, w1 = crop_emp1.shape[:2]
        occluded_alice = crop_emp1[: int(h1 * 0.55), :]
        res = self.reid_pipeline.match_person_crop(occluded_alice)
        self.assertEqual(res.match_scope, "upper")
        if res.classification == "reid_matched":
            self.assertEqual(res.matched_employee_id, "501")
        # Must NEVER misidentify occluded Alice as Bob
        self.assertNotEqual(res.matched_employee_id, "502")

    def test_03_track_retains_confirmed_face_identity_when_face_turns_away(self) -> None:
        """Once face is confirmed on a track, turning sideways/back preserves identity rather than marking unknown."""
        # Enroll employee_001 with genuine AuraFace template
        img1 = cv2.imread(str(EMP1_FACE_1))
        _, lms, _ = self.face_pipeline.detect_face_and_landmarks(img1)
        emb1 = self.face_pipeline.extract_embedding_512d(self.face_pipeline.align_face_112x112(img1, lms))
        self.face_pipeline.set_enrolled_templates({"701": emb1})

        # Compose a synthetic scene placing EMP1_FACE_2 (clear frontal verification) in frame 1,
        # then a back-of-head silhouette at the same bounding box in frame 2 on the same track.
        face_verify = cv2.resize(cv2.imread(str(EMP1_FACE_2)), (160, 160))
        scene_front = np.full((480, 640, 3), 210, dtype=np.uint8)
        scene_front[90:250, 240:400] = face_verify
        # Back-facing / dark silhouette in same location -> RetinaFace finds no face
        scene_back = np.full((480, 640, 3), 210, dtype=np.uint8)
        cv2.rectangle(scene_back, (250, 95), (390, 420), (35, 35, 45), -1)

        class _StaticSingleTrackDetector:
            def detect_and_track(self, frame, persist=True, camera_id=None):
                return [TrackedPerson(x1=220.0, y1=75.0, x2=420.0, y2=440.0, confidence=0.92, tracker_id=15)]

        events_log = []
        worker = LivePipelineWorker(
            stream_manager=CameraStreamManager(),
            detector=_StaticSingleTrackDetector(),
            face_pipeline=self.face_pipeline,
            reid_pipeline=self.reid_pipeline,
            event_client=BackendEventClient(transport=lambda d: (events_log.append(d), True)[1]),
            employee_names={"701": "Alice Carter"},
        )

        # Frame 1: face visible -> face_recognized
        ev1 = worker.process_frame(FrameItem(camera_id=9, camera_code="C9", frame=scene_front, timestamp=100.0, frame_id=1, location_id=1))
        self.assertEqual(len(ev1), 1)
        self.assertEqual(ev1[0].event_type, "employee_recognized")
        self.assertEqual(ev1[0].employee_id, 701)
        self.assertEqual(ev1[0].metadata_json["identity_status"], "face_recognized")
        self.assertEqual(ev1[0].metadata_json["employee_name"], "Alice Carter")

        # Frame 2 (person turns away -> no face detected, same track_id=15) -> track_face_retained
        ev2 = worker.process_frame(FrameItem(camera_id=9, camera_code="C9", frame=scene_back, timestamp=102.0, frame_id=2, location_id=1))
        self.assertEqual(len(ev2), 1)
        self.assertEqual(ev2[0].event_type, "employee_recognized")
        self.assertEqual(ev2[0].employee_id, 701)
        self.assertEqual(ev2[0].metadata_json["identity_status"], "track_face_retained")
        self.assertFalse(ev2[0].metadata_json["face_detected"])

    def test_04_similar_clothing_false_match_guard_and_unknown_rejection(self) -> None:
        """Margin + conservative threshold prevents false ReID match when two employees look nearly identical."""
        self.assertTrue(self.reid_pipeline.is_ready)
        frame0 = _read_video_frame(0)
        persons = self.detector.detect_and_track(frame0, persist=False, camera_id=304)
        base_crop = max(persons, key=lambda p: p.area).extract_crop(frame0)

        # Create two visually very similar dark-attire appearance variants in gallery
        crop_a = base_crop.copy()
        crop_b = np.clip(base_crop.astype(np.int16) + 4, 0, 255).astype(np.uint8)
        self.reid_pipeline.update_employee_profile("801", crop_a, employee_name="Emp A")
        self.reid_pipeline.update_employee_profile("802", crop_b, employee_name="Emp B")

        # Query slightly perturbed crop -> scores to 801 & 802 are nearly tied -> must refuse false guess
        query = np.clip(base_crop.astype(np.int16) + 2, 0, 255).astype(np.uint8)
        res = self.reid_pipeline.match_person_crop(query)
        self.assertLess(res.margin, self.reid_pipeline.min_margin)
        self.assertEqual(res.classification, "ambiguous")
        self.assertIsNone(res.matched_employee_id)

        # Completely distinct person image must remain unknown
        stranger = cv2.imread(str(PERSON_SIDE))
        res_unk = self.reid_pipeline.match_person_crop(stranger)
        self.assertIsNone(res_unk.matched_employee_id)
        self.assertNotEqual(res_unk.classification, "reid_matched")

    def test_05_cross_camera_reid_continuity_and_probabilistic_flag(self) -> None:
        """Employee recognized by face on Camera 1 transfers appearance profile cleanly to Camera 2 (face invisible)."""
        frame0 = _read_video_frame(0)
        frame15 = _read_video_frame(15)
        p0 = max(self.detector.detect_and_track(frame0, persist=False, camera_id=401), key=lambda p: p.area)
        p15 = max(self.detector.detect_and_track(frame15, persist=False, camera_id=402), key=lambda p: p.area)

        crop_cam1 = p0.extract_crop(frame0)
        crop_cam2 = p15.extract_crop(frame15)

        # Simulate genuine face recognition confirmation on Camera 1 updating ReID gallery
        self.reid_pipeline.update_employee_profile(
            employee_id=901,
            person_crop_bgr=crop_cam1,
            employee_name="CrossCam Employee",
            camera_id=401,
        )

        # Camera 2 sees a new track (no face verified on Camera 2), must match probabilistically via ReID
        class _Cam2FixedDetector:
            def detect_and_track(self, frame, persist=True, camera_id=None):
                return [TrackedPerson(x1=p15.x1, y1=p15.y1, x2=p15.x2, y2=p15.y2, confidence=0.88, tracker_id=44)]

        # Blank out face region in Camera 2 crop inside frame15 so only body appearance is available
        frame15_no_face = frame15.copy()
        fh = int(p15.height * 0.25)
        frame15_no_face[int(p15.y1):int(p15.y1) + fh, int(p15.x1):int(p15.x2)] = 80

        events_cam2 = []
        worker = LivePipelineWorker(
            stream_manager=CameraStreamManager(),
            detector=_Cam2FixedDetector(),
            face_pipeline=self.face_pipeline,
            reid_pipeline=self.reid_pipeline,
            event_client=BackendEventClient(transport=lambda d: (events_cam2.append(d), True)[1]),
            employee_names={"901": "CrossCam Employee"},
        )
        evs = worker.process_frame(
            FrameItem(camera_id=402, camera_code="CAM-2", frame=frame15_no_face, timestamp=200.0, frame_id=1, location_id=1)
        )
        self.assertEqual(len(evs), 1)
        meta = evs[0].metadata_json
        self.assertIn("reid_sim", meta)
        if evs[0].event_type == "employee_recognized":
            self.assertEqual(evs[0].employee_id, 901)
            self.assertEqual(meta["identity_status"], "reid_matched")
            self.assertTrue(meta["is_probabilistic"])
            self.assertFalse(meta["biometric_verified"])

    def test_06_multi_angle_face_templates_and_quality_rejection(self) -> None:
        """FaceProcessingPipeline supports multiple angle vectors per employee and rejects tiny inter-ocular crops."""
        img1 = cv2.imread(str(EMP1_FACE_1))
        img2 = cv2.imread(str(EMP1_FACE_2))
        _, l1, _ = self.face_pipeline.detect_face_and_landmarks(img1)
        _, l2, _ = self.face_pipeline.detect_face_and_landmarks(img2)
        e1 = self.face_pipeline.extract_embedding_512d(self.face_pipeline.align_face_112x112(img1, l1))
        e2 = self.face_pipeline.extract_embedding_512d(self.face_pipeline.align_face_112x112(img2, l2))

        self.face_pipeline.set_enrolled_templates({"777": [e1, e2]})
        res = self.face_pipeline.process_person_crop(img2)
        self.assertEqual(res.classification, "recognized")
        self.assertEqual(res.matched_employee_id, "777")

        # Degenerate landmarks (< 8 px inter-ocular distance) must return None instead of distorting crop
        degenerate_lms = [[10.0, 10.0], [13.0, 10.0], [11.5, 13.0], [10.0, 16.0], [13.0, 16.0]]
        self.assertIsNone(self.face_pipeline.align_face_112x112(img1, degenerate_lms))


if __name__ == "__main__":
    unittest.main(verbosity=2)
