# Task Report: Repair Existing RetinaFace Face Detection Pipeline

## Summary
Repaired the RetinaFace ResNet34 face detection and 5-point landmark extraction integration in `ai_engine/pipeline/face_pipeline.py`.

## Root Cause
1. **Uninitialized Git Submodule:** `git submodule status` reported `-97a0b04622a90f6bc4b40c1305c206260ec90b5a ai_engine/third_party/retinaface-pytorch`. The `ai_engine/third_party/retinaface-pytorch` directory existed as an empty folder without the submodule checkout (`config.py`, `models/`, `layers/`, `utils/`), causing `from config import get_config` in `ai_engine/pipeline/face_pipeline.py` to fail with `ModuleNotFoundError: No module named 'config'` and fall back to `RETINAFACE_AVAILABLE = False`.
2. **Import Precedence & Input/Bound Guards:** In `ai_engine/pipeline/face_pipeline.py`, `RETINAFACE_THIRD_PARTY_DIR` was only inserted into `sys.path` if not already present (leaving it vulnerable to shadowing if later entries moved ahead of it), `detect_face_and_landmarks()` did not guard against `None` or zero-size images, and decoded boxes were not clamped to original image bounds `[0, w] x [0, h]` after 32-pixel padding.

## Changes Made
1. **Initialized RetinaFace Submodule:**
   - Ran `git submodule update --init ai_engine/third_party/retinaface-pytorch`, checking out commit `97a0b04622a90f6bc4b40c1305c206260ec90b5a` (`yakhyo/retinaface-pytorch`).
2. **Hardened `ai_engine/pipeline/face_pipeline.py`:**
   - Ensured `RETINAFACE_THIRD_PARTY_DIR` is placed at `sys.path[0]` prior to importing `config`, `models.retinaface`, `layers.functions.prior_box`, and `utils.box_utils`, with an actionable log hint if the submodule directory is uninitialized.
   - Added `image is None or image.size == 0` guard in `detect_face_and_landmarks()`.
   - Clamped returned bounding-box coordinates `[x1, y1, x2, y2]` to `[0.0, float(w)]` and `[0.0, float(h)]`.
3. **Added Focused Test Suite (`tests/test_retinaface_face_pipeline.py`):**
   - `test_01_retinaface_submodule_and_imports_available`: Verifies submodule files, weights, `RETINAFACE_AVAILABLE == True`, and model/ONNX session loading.
   - `test_02_detect_face_and_landmarks_on_sample_image`: Verifies real face detection (`conf >= FACE_CONFIDENCE_THRESHOLD`), bounded box coordinates, and 5 valid `(x, y)` facial landmarks on `tests/sample_face.jpg`.
   - `test_03_end_to_end_crop_alignment_and_512d_embedding`: Verifies end-to-end `process_person_crop()` on `ai_engine/datasets/face_recognition/employee_001/face_01.jpg` and `face_02.jpg` produces `112x112` aligned crops, L2-normalized 512D AuraFace embeddings (`norm ≈ 1.0`), and strong genuine cosine similarity (`> 0.5`).
   - `test_04_handles_empty_blank_and_tiny_inputs_gracefully`: Verifies `None`, `10x10`, and blank `200x200` inputs safely return no detection (`face_detected=False`, `classification="no_face"`).

## Commands Executed & Verification Results

| Command | Outcome | Notes |
| --- | --- | --- |
| `git submodule update --init ai_engine/third_party/retinaface-pytorch` | Passed | Checked out `97a0b04622a90f6bc4b40c1305c206260ec90b5a` |
| `.\ai_engine\.venv\Scripts\python.exe tests\test_retinaface_face_pipeline.py -v` | Passed (4/4 in 8.856s) | Real RetinaFace + AuraFace inference on test images |
| `.\ai_engine\.venv\Scripts\python.exe tests\test_stream_manager_pipeline.py -v` | Passed (14/14 in 13.760s) | Verified zero regression in stream, YOLO11s/ByteTrack, and face pipeline tests |

## Preserved Scope & Constraints
- No dummy detections, mocked landmarks, or synthetic face results were introduced.
- AuraFace ONNX embedding extraction, YOLO11s, ByteTrack, webcam streaming, RTSP streaming, and IP camera handling were preserved.
- Employee enrollment, database schemas, Alembic migrations, template synchronization, and `.env` were not modified.

## Remaining Limitations
- Running on CPU (`device=cpu`) because CUDA/`nvidia-smi` is not present on this machine.
- Employee face templates are still only loaded from `runs/employee_enrollment/employee_templates.npz` (which does not exist yet); syncing templates from PostgreSQL / enrollment API remains out of scope for this task.
- Legacy standalone scripts in `tests/test_retinaface.py`, `tests/test_face_alignment.py`, `tests/test_face_quality.py`, and `tests/test_person_face_integration.py` require a CUDA GPU and `1.mp4` at the project root, so they were not executed here.
