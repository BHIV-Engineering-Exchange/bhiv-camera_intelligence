"""
Edge Frame Access Bridge & Internal Streaming Microservice
Serves low-latency camera snapshots and MJPEG video streams over loopback interface (127.0.0.1).
Reuses existing RTSP stream workers without duplicating camera connections.
"""

import asyncio
import logging
import threading
import time
from typing import Any
import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Query, Response, Request, Body, status
from fastapi.responses import StreamingResponse
import uvicorn

from ai_engine.stream.stream_manager import CameraStreamManager
from ai_engine.stream.camera_config import CameraStatus
from ai_engine.utils.security import sanitize_stream_uri

logger = logging.getLogger(__name__)


def create_edge_frame_app(
    stream_manager: CameraStreamManager,
    max_viewers_per_camera: int = 10,
    sync_handler: Any = None,
    webcam_status_handler: Any = None,
    webcam_prefs_handler: Any = None,
    camera_start_handler: Any = None,
    camera_stop_handler: Any = None,
    face_pipeline: Any = None,
    face_pipeline_getter: Any = None,
    telemetry_handler: Any = None,
) -> FastAPI:
    """Factory to create the internal loopback frame bridge ASGI application."""
    app = FastAPI(
        title="Edge Frame Access Bridge",
        description="Internal loopback video frame delivery microservice",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
    )

    # Active viewer counters per camera ID: {camera_id: count}
    active_viewers: dict[int, int] = {}
    viewer_lock = threading.Lock()

    @app.get("/internal/health")
    def get_internal_health():
        """Return live health metrics and viewer telemetry for all camera streams."""
        with viewer_lock:
            viewers_snapshot = dict(active_viewers)
        payload: dict[str, Any] = {
            "status": "healthy",
            "camera_count": stream_manager.camera_count,
            "online_count": stream_manager.online_count,
            "active_viewers": viewers_snapshot,
            "cameras": stream_manager.get_all_health_dicts(),
        }
        if telemetry_handler:
            try:
                extra = telemetry_handler() or {}
                if isinstance(extra, dict):
                    for key in (
                        "service_status",
                        "uptime_seconds",
                        "started_at",
                        "last_sync_at",
                        "last_sync_error",
                        "hardware",
                        "pipeline",
                        "telemetry_dispatcher",
                        "workstations",
                    ):
                        if key in extra:
                            payload[key] = extra[key]
            except Exception as exc:
                logger.warning("Telemetry handler error during /internal/health: %s", exc)
        return payload

    @app.get("/internal/cameras/{camera_id}/snapshot")
    def get_snapshot(
        camera_id: int,
        quality: int = Query(default=80, ge=30, le=100, description="JPEG compression quality"),
        max_age: float = Query(default=5.0, ge=0.5, le=30.0, description="Max frame age in seconds"),
    ):
        """
        Retrieve a single fresh JPEG frame from the existing RTSP worker buffer.
        Never opens a new RTSP connection.
        """
        with stream_manager._lock:
            worker = stream_manager._workers.get(camera_id)

        if not worker:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Camera ID {camera_id} is not registered in Edge Ingestion Service.",
            )

        if worker.health.status not in (CameraStatus.ONLINE, CameraStatus.DEGRADED):
            reason = f" ({worker.health.last_error})" if worker.health.last_error else ""
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Camera '{worker.config.camera_code}' is currently {worker.health.status.value.upper()}{reason}.",
            )

        frame_item = stream_manager.get_latest_frame(camera_id, max_age_seconds=max_age)
        if frame_item is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"No fresh frame available for camera '{worker.config.camera_code}' (older than {max_age}s or offline).",
            )

        # Encode frame to JPEG
        encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), quality]
        ret, jpeg_buffer = cv2.imencode(".jpg", frame_item.frame, encode_params)
        if not ret:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to encode frame into JPEG format.",
            )

        age_ms = round((time.time() - frame_item.timestamp) * 1000.0, 1)

        headers = {
            "Content-Type": "image/jpeg",
            "X-Camera-ID": str(camera_id),
            "X-Camera-Code": worker.config.camera_code,
            "X-Frame-ID": str(frame_item.frame_id),
            "X-Frame-Timestamp": str(frame_item.timestamp),
            "X-Frame-Age-Ms": str(age_ms),
            "X-Camera-Status": worker.health.status.value,
            "Cache-Control": "no-cache, no-store, must-revalidate",
        }

        return Response(content=jpeg_buffer.tobytes(), media_type="image/jpeg", headers=headers)

    @app.get("/internal/cameras/{camera_id}/stream")
    async def get_mjpeg_stream(
        request: Request,
        camera_id: int,
        fps: float = Query(default=5.0, ge=0.5, le=30.0, description="Streaming frame rate limit"),
        quality: int = Query(default=75, ge=30, le=100, description="JPEG quality"),
        max_age: float = Query(default=5.0, ge=1.0, le=30.0, description="Max frame staleness"),
        max_frames: int | None = Query(default=None, ge=1, description="Optional maximum frames limit"),
    ):
        """
        Stream live multipart/x-mixed-replace MJPEG video from the existing frame buffer.
        Enforces concurrent viewer limits and performs zero redundant JPEG encoding.
        """
        with stream_manager._lock:
            worker = stream_manager._workers.get(camera_id)

        if not worker:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Camera ID {camera_id} is not registered in Edge Ingestion Service.",
            )

        if worker.health.status not in (CameraStatus.ONLINE, CameraStatus.DEGRADED):
            reason = f" ({worker.health.last_error})" if worker.health.last_error else ""
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Camera '{worker.config.camera_code}' is currently {worker.health.status.value.upper()}{reason}.",
            )

        # Enforce viewer limit
        with viewer_lock:
            current_viewers = active_viewers.get(camera_id, 0)
            if current_viewers >= max_viewers_per_camera:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Maximum concurrent viewers limit ({max_viewers_per_camera}) reached for camera {worker.config.camera_code}.",
                )
            active_viewers[camera_id] = current_viewers + 1

        logger.info(
            "New MJPEG viewer connected to camera %s (Active viewers: %d/%d)",
            worker.config.camera_code,
            active_viewers[camera_id],
            max_viewers_per_camera,
        )

        interval = 1.0 / max(0.5, min(fps, 30.0))
        encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), quality]

        async def mjpeg_frame_generator():
            last_timestamp = 0.0
            frames_yielded = 0
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    if max_frames is not None and frames_yielded >= max_frames:
                        break

                    frame_item = stream_manager.get_latest_frame(camera_id, max_age_seconds=max_age)

                    if frame_item is not None and frame_item.timestamp != last_timestamp:
                        last_timestamp = frame_item.timestamp

                        # Encode to JPEG
                        ret, buffer = cv2.imencode(".jpg", frame_item.frame, encode_params)
                        if ret:
                            jpeg_bytes = buffer.tobytes()
                            boundary_part = (
                                b"--frame\r\n"
                                b"Content-Type: image/jpeg\r\n"
                                b"Content-Length: " + str(len(jpeg_bytes)).encode() + b"\r\n"
                                b"X-Timestamp: " + str(frame_item.timestamp).encode() + b"\r\n\r\n"
                                + jpeg_bytes + b"\r\n"
                            )
                            yield boundary_part
                            frames_yielded += 1

                    await asyncio.sleep(interval)
            except (asyncio.CancelledError, GeneratorExit):
                logger.debug("Client disconnected from camera %s MJPEG stream.", worker.config.camera_code)
            finally:
                with viewer_lock:
                    if camera_id in active_viewers:
                        active_viewers[camera_id] = max(0, active_viewers[camera_id] - 1)
                        logger.info(
                            "MJPEG viewer disconnected from camera %s (Remaining: %d)",
                            worker.config.camera_code,
                            active_viewers[camera_id],
                        )

        return StreamingResponse(
            mjpeg_frame_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "X-Camera-ID": str(camera_id),
                "X-Camera-Code": worker.config.camera_code,
            },
        )

    @app.post("/internal/sync")
    def trigger_sync():
        """Trigger immediate configuration sync."""
        if sync_handler:
            res = sync_handler()
            return {"status": "sync_triggered", "result": res}
        return {"status": "no_sync_handler"}

    @app.get("/internal/webcam/preferences")
    def get_webcam_preferences():
        """Return persisted webcam consent/auto-start preference and active webcam states."""
        if webcam_status_handler:
            return webcam_status_handler()
        return {"consent_granted": False, "auto_start_enabled": False, "webcams": []}

    @app.post("/internal/webcam/preferences")
    def update_webcam_preferences(payload: dict[str, Any] = Body(default={})):
        """Update webcam consent and auto-start preferences."""
        if not webcam_prefs_handler:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail="Webcam preference handler is not configured.",
            )
        return webcam_prefs_handler(
            consent_granted=payload.get("consent_granted"),
            auto_start_enabled=payload.get("auto_start_enabled"),
        )

    @app.post("/internal/cameras/test-connection")
    def test_camera_connection(payload: dict[str, Any] = Body(default={})):
        """
        Probe a webcam index, RTSP/ONVIF stream URL, or video file with OpenCV
        without registering a permanent worker or logging credentials.
        """
        raw_uri = payload.get("stream_uri")
        webcam_idx = payload.get("webcam_index")
        camera_type = str(payload.get("camera_type") or "rtsp").lower()

        target: int | str | None = None
        if camera_type == "webcam" or webcam_idx is not None:
            try:
                idx = int(webcam_idx if webcam_idx is not None else (raw_uri or 0))
                if idx < 0:
                    return {
                        "connected": False,
                        "status": "invalid",
                        "message": "Webcam device index must be 0 or greater.",
                        "safe_uri": str(idx),
                        "resolution": None,
                    }
                target = idx
                safe_uri = f"webcam://{idx}"
            except (TypeError, ValueError):
                return {
                    "connected": False,
                    "status": "invalid",
                    "message": "Invalid webcam device index.",
                    "safe_uri": "webcam://invalid",
                    "resolution": None,
                }
        elif isinstance(raw_uri, str) and raw_uri.strip():
            target = raw_uri.strip()
            safe_uri = sanitize_stream_uri(target)
        else:
            return {
                "connected": False,
                "status": "invalid",
                "message": "Stream URL or webcam index is required to test connection.",
                "safe_uri": None,
                "resolution": None,
            }

        cap = None
        try:
            cap = cv2.VideoCapture(target)
            if hasattr(cap, "set"):
                try:
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                except Exception:
                    pass
                for prop_name in ("CAP_PROP_OPEN_TIMEOUT_MSEC", "CAP_PROP_READ_TIMEOUT_MSEC"):
                    prop = getattr(cv2, prop_name, None)
                    if prop is not None:
                        try:
                            cap.set(prop, 3000)
                        except Exception:
                            pass

            if not cap.isOpened():
                return {
                    "connected": False,
                    "status": "offline",
                    "message": f"Unable to open video source ({safe_uri}). Verify device power, URL/path, and credentials.",
                    "safe_uri": safe_uri,
                    "resolution": None,
                }

            ret, frame = cap.read()
            if not ret or frame is None or frame.size == 0:
                return {
                    "connected": False,
                    "status": "offline",
                    "message": f"Stream opened ({safe_uri}) but failed to decode an initial video frame.",
                    "safe_uri": safe_uri,
                    "resolution": None,
                }

            h, w = frame.shape[:2]
            return {
                "connected": True,
                "status": "online",
                "message": f"Connection verified ({w}x{h} frame decoded).",
                "safe_uri": safe_uri,
                "resolution": f"{w}x{h}",
            }
        except Exception as e:
            return {
                "connected": False,
                "status": "error",
                "message": f"Connection test failed: {sanitize_stream_uri(str(e))}",
                "safe_uri": safe_uri,
                "resolution": None,
            }
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    @app.post("/internal/cameras/{camera_id}/start")
    def start_camera(camera_id: int, payload: dict[str, Any] = Body(default={})):
        """Start capture for a registered camera worker."""
        runtime_uri = payload.get("stream_uri")
        if camera_start_handler:
            try:
                res = camera_start_handler(
                    camera_id,
                    grant_consent=bool(payload.get("grant_consent", False)),
                    stream_uri=runtime_uri,
                )
            except TypeError:
                res = camera_start_handler(
                    camera_id,
                    grant_consent=bool(payload.get("grant_consent", False)),
                )
            if res.get("status") == "not_found":
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res.get("detail"))
            if res.get("status") == "consent_required":
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=res.get("detail"))
            return res
        if not stream_manager.start_camera(camera_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Camera ID {camera_id} is not registered in Edge Ingestion Service.",
            )
        return {"status": "started", "camera_id": camera_id}

    @app.post("/internal/cameras/{camera_id}/stop")
    def stop_camera(camera_id: int):
        """Immediately stop capture and release VideoCapture for a camera worker."""
        if camera_stop_handler:
            res = camera_stop_handler(camera_id)
            if res.get("status") == "not_found":
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res.get("detail"))
            return res
        if not stream_manager.stop_camera(camera_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Camera ID {camera_id} is not registered in Edge Ingestion Service.",
            )
        return {"status": "stopped", "camera_id": camera_id}

    @app.post("/internal/face/extract-embedding")
    async def extract_face_embedding(request: Request):
        """
        Extract a genuine 512D AuraFace L2-normalized embedding from uploaded image bytes
        using RetinaFace ResNet34 detection + 5-point affine alignment + AuraFace ONNX.
        Never logs raw biometric vectors or persists uploaded images to disk.
        """
        active_face_pipeline = face_pipeline_getter() if face_pipeline_getter else face_pipeline
        if (
            active_face_pipeline is None
            or getattr(active_face_pipeline, "retinaface_model", None) is None
            or getattr(active_face_pipeline, "auraface_session", None) is None
        ):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Face processing models (RetinaFace + AuraFace) are not initialized on Edge service.",
            )

        raw_bytes = await request.body()
        if not raw_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Empty image payload provided.",
            )
        if len(raw_bytes) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Image exceeds maximum allowed size (10MB).",
            )

        np_buf = np.frombuffer(raw_bytes, dtype=np.uint8)
        img_bgr = cv2.imdecode(np_buf, cv2.IMREAD_COLOR)
        if img_bgr is None or img_bgr.size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported or corrupted image format. Upload JPEG, PNG, or WebP.",
            )

        img_h, img_w = img_bgr.shape[:2]
        face_box, landmarks, face_conf = active_face_pipeline.detect_face_and_landmarks(img_bgr)
        if face_box is None or landmarks is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="No clear human face detected in the uploaded portrait photo. Please upload a clear frontal face image.",
            )

        aligned_face = active_face_pipeline.align_face_112x112(img_bgr, landmarks)
        if aligned_face is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Failed to align detected face landmarks to 112x112 canonical reference.",
            )

        embedding = active_face_pipeline.extract_embedding_512d(aligned_face)
        if embedding is None or embedding.shape[0] != 512:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Failed to extract a valid 512-dimensional AuraFace embedding.",
            )

        return {
            "embedding": [float(v) for v in embedding.tolist()],
            "embedding_dim": int(embedding.shape[0]),
            "model_name": "auraface_v1_glintr100",
            "model_version": "v1",
            "face_confidence": round(float(face_conf), 4),
            "quality_score": round(float(min(1.0, max(0.0, face_conf))), 4),
            "face_bbox": [round(float(v), 2) for v in face_box],
            "landmarks": [[round(float(pt[0]), 2), round(float(pt[1]), 2)] for pt in landmarks],
            "image_width": int(img_w),
            "image_height": int(img_h),
        }

    return app


class EdgeFrameServer:
    """
    Manager for the background loopback frame server.
    Spins up uvicorn in a dedicated daemon thread.
    """

    def __init__(
        self,
        stream_manager: CameraStreamManager,
        host: str = "127.0.0.1",
        port: int = 8001,
        max_viewers_per_camera: int = 10,
        sync_handler: Any = None,
        webcam_status_handler: Any = None,
        webcam_prefs_handler: Any = None,
        camera_start_handler: Any = None,
        camera_stop_handler: Any = None,
        face_pipeline: Any = None,
        face_pipeline_getter: Any = None,
        telemetry_handler: Any = None,
    ):
        self.host = host
        self.port = port
        self.stream_manager = stream_manager
        self.app = create_edge_frame_app(
            stream_manager=stream_manager,
            max_viewers_per_camera=max_viewers_per_camera,
            sync_handler=sync_handler,
            webcam_status_handler=webcam_status_handler,
            webcam_prefs_handler=webcam_prefs_handler,
            camera_start_handler=camera_start_handler,
            camera_stop_handler=camera_stop_handler,
            face_pipeline=face_pipeline,
            face_pipeline_getter=face_pipeline_getter,
            telemetry_handler=telemetry_handler,
        )
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def start(self):
        """Start the internal frame server on localhost."""
        if self._thread and self._thread.is_alive():
            return

        config = uvicorn.Config(
            app=self.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)

        self._thread = threading.Thread(
            target=self._server.run,
            name="EdgeFrameServer",
            daemon=True,
        )
        self._thread.start()
        logger.info("Started Edge Frame Access Server on http://%s:%d", self.host, self.port)

    def stop(self):
        """Gracefully terminate the internal frame server."""
        if self._server:
            self._server.should_exit = True
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        logger.info("Edge Frame Access Server stopped.")
