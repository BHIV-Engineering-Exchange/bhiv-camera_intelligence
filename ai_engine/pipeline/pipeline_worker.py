"""
Live Detection & Streaming Inference Worker
Orchestrates Person Detection, ByteTrack Tracking, Face Biometrics, and Event Dispatching.
"""

import inspect
import logging
import threading
import time
from typing import Any

from ai_engine.config import TRACK_FACE_RETENTION_SECONDS
from ai_engine.stream.stream_manager import CameraStreamManager
from ai_engine.stream.frame_buffer import FrameItem
from ai_engine.pipeline.detector import PersonDetector, TrackedPerson
from ai_engine.pipeline.tracker import StreamTrackerManager
from ai_engine.pipeline.face_pipeline import FaceProcessingPipeline, FaceRecognitionResult
from ai_engine.pipeline.reid_pipeline import PersonReIDPipeline
from ai_engine.client.event_client import BackendEventClient, DetectionPayload
from ai_engine.analytics.occupancy_tracker import MultiZoneManager

logger = logging.getLogger(__name__)


class LivePipelineWorker:
    """
    Decoupled processing worker running inference over frames received from CameraStreamManager.
    Decoupled from camera I/O: Slow inference or frame dropping will never block or stall camera decoding.
    """

    def __init__(
        self,
        stream_manager: CameraStreamManager,
        detector: PersonDetector,
        face_pipeline: FaceProcessingPipeline | None = None,
        event_client: BackendEventClient | None = None,
        zone_manager: MultiZoneManager | None = None,
        enable_face_recognition: bool = True,
        reid_pipeline: PersonReIDPipeline | None = None,
        employee_names: dict[str, str] | None = None,
        track_face_retention_seconds: float = TRACK_FACE_RETENTION_SECONDS,
    ):
        self.stream_manager = stream_manager
        self.detector = detector
        self.face_pipeline = face_pipeline
        self.reid_pipeline = reid_pipeline
        self.event_client = event_client or BackendEventClient()
        self.zone_manager = zone_manager
        self.enable_face_recognition = enable_face_recognition and (face_pipeline is not None)
        self._employee_names: dict[str, str] = dict(employee_names or {})
        self.track_face_retention_seconds = track_face_retention_seconds

        self._trackers: dict[int, StreamTrackerManager] = {}
        self._camera_frame_seq: dict[int, int] = {}
        try:
            params = inspect.signature(self.detector.detect_and_track).parameters
            self._detector_supports_camera_id = (
                "camera_id" in params
                or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            )
        except Exception:
            self._detector_supports_camera_id = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        # Telemetry & Performance Counters
        self.total_frames_processed = 0
        self.total_persons_detected = 0
        self.total_events_generated = 0
        self.avg_inference_latency_ms = 0.0

    def set_employee_names(self, names: dict[str, str]) -> None:
        self._employee_names = dict(names or {})

    def _get_tracker(self, camera_id: int) -> StreamTrackerManager:
        if camera_id not in self._trackers:
            self._trackers[camera_id] = StreamTrackerManager(camera_id=camera_id)
        return self._trackers[camera_id]

    def start(self):
        """Start the live inference pipeline thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._inference_loop,
            name="LivePipelineWorker",
            daemon=True,
        )
        self._thread.start()
        logger.info("LivePipelineWorker started.")

    def stop(self, timeout: float = 3.0):
        """Stop the inference pipeline thread."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        logger.info("LivePipelineWorker stopped.")

    def process_frame(self, frame_item: FrameItem) -> list[DetectionPayload]:
        """
        Process a single sampled frame incrementally:
        1. YOLO11s Person Detection & ByteTrack tracking
        2. RetinaFace landmark extraction on person crops (if enabled)
        3. AuraFace 512D embedding & cosine verification (if enabled)
        4. Event generation & dispatching
        """
        start_t = time.perf_counter()
        frame_h, frame_w = frame_item.frame.shape[:2]

        if self._detector_supports_camera_id:
            persons: list[TrackedPerson] = self.detector.detect_and_track(
                frame_item.frame,
                persist=True,
                camera_id=frame_item.camera_id,
            )
        else:
            persons = self.detector.detect_and_track(
                frame_item.frame,
                persist=True,
            )

        latency = (time.perf_counter() - start_t) * 1000.0
        # Rolling average latency
        self.avg_inference_latency_ms = (
            0.9 * self.avg_inference_latency_ms + 0.1 * latency
            if self.avg_inference_latency_ms > 0
            else latency
        )
        self.total_frames_processed += 1
        self.total_persons_detected += len(persons)

        tracker_mgr = self._get_tracker(frame_item.camera_id)
        frame_seq = self._camera_frame_seq.get(frame_item.camera_id, 0) + 1
        self._camera_frame_seq[frame_item.camera_id] = frame_seq
        generated_events: list[DetectionPayload] = []

        for person in persons:
            ephemeral_tracker_id = tracker_mgr.format_ephemeral_id(person.tracker_id)
            track = tracker_mgr.update_track(person.tracker_id, timestamp=frame_item.timestamp)

            event_type = "unknown_person"
            emp_id: int | None = None
            emp_name: str | None = None
            identity_status = "person_detected_no_face"
            identity_method = "none"

            metadata: dict[str, Any] = {
                "bbox": [round(c, 1) for c in person.box_xyxy],
                "frame_width": int(frame_w),
                "frame_height": int(frame_h),
                "frame_seq": frame_seq,
                "detector_conf": round(person.confidence, 4),
                "detection_source": "person_detector",
                "face_detected": False,
            }

            crop = person.extract_crop(frame_item.frame)
            has_valid_crop = crop.size > 0 and crop.shape[0] >= 30 and crop.shape[1] >= 30

            # Step A: Biometric Face Detection & Recognition (RetinaFace + AuraFace)
            face_res: FaceRecognitionResult | None = None
            if has_valid_crop and self.enable_face_recognition and self.face_pipeline:
                face_res = self.face_pipeline.process_person_crop(crop)
                if face_res.face_detected:
                    metadata["face_detected"] = True
                    metadata["face_conf"] = round(face_res.face_confidence, 4)
                    metadata["face_sim"] = round(face_res.max_similarity, 4)

                    if face_res.classification == "recognized" and face_res.matched_employee_id:
                        try:
                            emp_id = int(face_res.matched_employee_id)
                            emp_name = self._employee_names.get(str(emp_id))
                            person.recognized_employee_id = emp_id
                            event_type = "employee_recognized"
                            identity_status = "face_recognized"
                            identity_method = "face"
                            if track is not None:
                                track.set_identity(
                                    employee_id=emp_id,
                                    confidence=face_res.max_similarity,
                                    source="face",
                                    employee_name=emp_name,
                                    timestamp=frame_item.timestamp,
                                )
                            if self.reid_pipeline is not None and self.reid_pipeline.is_ready:
                                self.reid_pipeline.update_employee_profile(
                                    employee_id=emp_id,
                                    person_crop_bgr=crop,
                                    employee_name=emp_name,
                                    camera_id=frame_item.camera_id,
                                )
                        except ValueError:
                            emp_id = None
                    elif face_res.classification == "unknown":
                        # Only clear an existing face-verified track if multiple consecutive clear faces mismatch
                        if track is not None and track.recognized_employee_id is not None:
                            if face_res.face_confidence >= 0.85:
                                track.face_mismatch_streak += 1
                                if track.face_mismatch_streak >= 2:
                                    track.clear_identity()
                            identity_status = "face_unrecognized"
                        else:
                            identity_status = "face_unrecognized"
                        identity_method = "face"

            # Step B: If face was not clearly recognized on this frame (side/back/occluded/low-quality),
            # preserve existing confirmed face identity on this ByteTrack track before falling back.
            if emp_id is None and track is not None and track.recognized_employee_id is not None:
                verified_age = frame_item.timestamp - (track.last_verified_at or frame_item.timestamp)
                if (
                    track.recognition_source == "face"
                    and verified_age <= self.track_face_retention_seconds
                ):
                    emp_id = track.recognized_employee_id
                    emp_name = track.recognized_employee_name or self._employee_names.get(str(emp_id))
                    person.recognized_employee_id = emp_id
                    event_type = "employee_recognized"
                    identity_status = "track_face_retained"
                    identity_method = "track_retention"

            # Step C: Probabilistic Person Re-Identification (appearance gallery fallback when no face identity)
            if (
                emp_id is None
                and has_valid_crop
                and self.reid_pipeline is not None
                and self.reid_pipeline.is_ready
                and self.reid_pipeline.profile_count > 0
            ):
                reid_res = self.reid_pipeline.match_person_crop(crop)
                metadata["reid_sim"] = round(reid_res.similarity, 4)
                metadata["reid_scope"] = reid_res.match_scope
                metadata["reid_classification"] = reid_res.classification
                if reid_res.classification == "reid_matched" and reid_res.matched_employee_id is not None:
                    try:
                        emp_id = int(reid_res.matched_employee_id)
                        emp_name = reid_res.employee_name or self._employee_names.get(str(emp_id))
                        person.recognized_employee_id = emp_id
                        event_type = "employee_recognized"
                        identity_status = "reid_matched"
                        identity_method = "reid_probabilistic"
                        metadata["is_probabilistic"] = True
                        metadata["biometric_verified"] = False
                        if track is not None:
                            track.set_identity(
                                employee_id=emp_id,
                                confidence=reid_res.similarity,
                                source="reid_probabilistic",
                                employee_name=emp_name,
                                timestamp=frame_item.timestamp,
                            )
                    except ValueError:
                        emp_id = None
                elif reid_res.classification == "ambiguous":
                    identity_status = "reid_ambiguous"

            metadata["identity_status"] = identity_status
            metadata["identity_method"] = identity_method
            if emp_name:
                metadata["employee_name"] = emp_name

            payload = DetectionPayload(
                camera_id=frame_item.camera_id,
                location_id=frame_item.location_id,
                event_type=event_type,
                confidence=person.confidence,
                employee_id=emp_id,
                tracker_id=ephemeral_tracker_id,
                metadata_json=metadata,
            )
            generated_events.append(payload)

            if self.event_client:
                self.event_client.dispatch_event(payload)

        # 5. Workstation Zone Occupancy & Inactivity Analysis
        if self.zone_manager:
            zone_events = self.zone_manager.process_frame(
                camera_id=frame_item.camera_id,
                frame_bgr=frame_item.frame,
                persons=persons,
                timestamp=frame_item.timestamp,
            )
            for ze in zone_events:
                generated_events.append(ze)
                if self.event_client:
                    self.event_client.dispatch_event(ze)

        self.total_events_generated += len(generated_events)
        return generated_events

    def _inference_loop(self):
        """Worker loop continuously pulling frames from camera buffers."""
        while not self._stop_event.is_set():
            frame_item = self.stream_manager.get_any_frame(timeout=0.1)
            if frame_item is None:
                continue

            try:
                self.process_frame(frame_item)
            except Exception as e:
                logger.error("Error processing frame from camera %d: %s", frame_item.camera_id, e)
