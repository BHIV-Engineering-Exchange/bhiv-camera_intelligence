"""
Focused Tests for Repaired RetinaFace Face Detection & Landmark Extraction Pipeline
Verifies genuine RetinaFace ResNet34 loading, 5-point facial landmark extraction,
112x112 alignment, and AuraFace 512D embedding integration using real repository fixtures.
"""

import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.config import (
    FACE_CONFIDENCE_THRESHOLD,
    RETINAFACE_MODEL_PATH,
    RETINAFACE_THIRD_PARTY_DIR,
)
from ai_engine.pipeline.face_pipeline import (
    FaceProcessingPipeline,
    RETINAFACE_AVAILABLE,
)


class TestRetinaFaceDetectionPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample_face_path = PROJECT_ROOT / "tests" / "sample_face.jpg"
        cls.emp_face_1 = (
            PROJECT_ROOT
            / "ai_engine"
            / "datasets"
            / "face_recognition"
            / "employee_001"
            / "face_01.jpg"
        )
        cls.emp_face_2 = (
            PROJECT_ROOT
            / "ai_engine"
            / "datasets"
            / "face_recognition"
            / "employee_001"
            / "face_02.jpg"
        )
        cls.pipeline = FaceProcessingPipeline(template_path=None)

    def test_01_retinaface_submodule_and_imports_available(self):
        """RetinaFace third-party submodule is initialized and importable."""
        self.assertTrue((RETINAFACE_THIRD_PARTY_DIR / "config.py").exists())
        self.assertTrue(RETINAFACE_MODEL_PATH.exists())
        self.assertTrue(RETINAFACE_AVAILABLE)
        self.assertIsNotNone(self.pipeline.retinaface_model)
        self.assertIsNotNone(self.pipeline.retinaface_cfg)
        self.assertIsNotNone(self.pipeline.auraface_session)

    def test_02_detect_face_and_landmarks_on_sample_image(self):
        """RetinaFace detects a genuine face box and 5 landmarks on tests/sample_face.jpg."""
        self.assertTrue(self.sample_face_path.exists())
        img = cv2.imread(str(self.sample_face_path))
        self.assertIsNotNone(img)
        h, w = img.shape[:2]

        box, landmarks, conf = self.pipeline.detect_face_and_landmarks(img)

        self.assertIsNotNone(box)
        self.assertIsNotNone(landmarks)
        self.assertGreaterEqual(conf, FACE_CONFIDENCE_THRESHOLD)

        x1, y1, x2, y2 = box
        self.assertGreaterEqual(x1, 0.0)
        self.assertGreaterEqual(y1, 0.0)
        self.assertLessEqual(x2, float(w))
        self.assertLessEqual(y2, float(h))
        self.assertGreater(x2, x1)
        self.assertGreater(y2, y1)

        self.assertEqual(len(landmarks), 5)
        for pt in landmarks:
            self.assertEqual(len(pt), 2)
            self.assertTrue(0.0 <= pt[0] <= float(w))
            self.assertTrue(0.0 <= pt[1] <= float(h))

    def test_03_end_to_end_crop_alignment_and_512d_embedding(self):
        """process_person_crop produces aligned 112x112 face and L2-normalized 512D embedding."""
        self.assertTrue(self.emp_face_1.exists())
        self.assertTrue(self.emp_face_2.exists())

        img1 = cv2.imread(str(self.emp_face_1))
        img2 = cv2.imread(str(self.emp_face_2))
        self.assertIsNotNone(img1)
        self.assertIsNotNone(img2)

        res1 = self.pipeline.process_person_crop(img1)
        res2 = self.pipeline.process_person_crop(img2)

        for res in (res1, res2):
            self.assertTrue(res.face_detected)
            self.assertIsNotNone(res.face_box)
            self.assertIsNotNone(res.landmarks_5pts)
            self.assertEqual(len(res.landmarks_5pts), 5)
            self.assertIsNotNone(res.aligned_crop)
            self.assertEqual(res.aligned_crop.shape, (112, 112, 3))
            self.assertIsNotNone(res.embedding_512d)
            self.assertEqual(len(res.embedding_512d), 512)
            norm = float(np.linalg.norm(res.embedding_512d))
            self.assertAlmostEqual(norm, 1.0, places=4)

        # Genuine embeddings from two portraits of the same employee should match strongly
        sim = float(np.dot(res1.embedding_512d, res2.embedding_512d))
        self.assertGreater(sim, 0.5)

    def test_04_handles_empty_blank_and_tiny_inputs_gracefully(self):
        """Blank, tiny, or None inputs return no detection without raising exceptions."""
        box_none, lm_none, conf_none = self.pipeline.detect_face_and_landmarks(None)
        self.assertIsNone(box_none)
        self.assertIsNone(lm_none)
        self.assertEqual(conf_none, 0.0)

        tiny = np.zeros((10, 10, 3), dtype=np.uint8)
        box_tiny, lm_tiny, conf_tiny = self.pipeline.detect_face_and_landmarks(tiny)
        self.assertIsNone(box_tiny)
        self.assertIsNone(lm_tiny)
        self.assertEqual(conf_tiny, 0.0)

        blank = np.zeros((200, 200, 3), dtype=np.uint8)
        res_blank = self.pipeline.process_person_crop(blank)
        self.assertFalse(res_blank.face_detected)
        self.assertEqual(res_blank.classification, "no_face")


if __name__ == "__main__":
    unittest.main()
