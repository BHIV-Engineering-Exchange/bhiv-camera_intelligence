"""
Edge Bridge Service
Facilitates secure communication between FastAPI backend and Edge Frame Access Bridge microservice.
Proxies JPEG snapshots and MJPEG streaming chunks without opening duplicate RTSP connections.
"""

import asyncio
import json
import logging
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator, Any
from urllib.parse import urlparse
import httpx
from fastapi import HTTPException, status

from app.core.config import settings
from app.services.rtsp_resolver import sanitize_rtsp_url

logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[3]
WEBCAM_PREFS_FILE = PROJECT_ROOT / "runs" / "webcam_preferences.json"


class EdgeBridgeService:
    """
    Bridge service for routing live video requests to the Edge Frame Server (127.0.0.1:8001).
    Ensures zero frame accumulation, graceful disconnects, and accurate error reporting.
    """

    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        self.base_url = (base_url or settings.EDGE_FRAME_SERVER_URL).rstrip("/")
        self.timeout = timeout or settings.EDGE_FRAME_TIMEOUT_SECONDS

    async def get_snapshot(
        self,
        camera_id: int,
        quality: int = 80,
        max_age: float = 5.0,
    ) -> tuple[bytes, dict[str, str]]:
        """
        Fetch a single decoded JPEG snapshot from the edge server.
        Returns: (raw_jpeg_bytes, response_headers)
        """
        url = f"{self.base_url}/internal/cameras/{camera_id}/snapshot"
        params = {"quality": quality, "max_age": max_age}

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(url, params=params)

                if resp.status_code == 200:
                    headers = {
                        "Content-Type": "image/jpeg",
                        "Cache-Control": resp.headers.get("Cache-Control", "no-cache, no-store, must-revalidate"),
                        "Pragma": "no-cache",
                    }
                    for h in ("X-Camera-ID", "X-Camera-Code", "X-Frame-Timestamp", "X-Camera-Status", "X-Frame-Age-Ms"):
                        if h in resp.headers:
                            headers[h] = resp.headers[h]
                    return resp.content, headers

                elif resp.status_code == 404:
                    detail = resp.json().get("detail", f"Camera ID {camera_id} is not registered on Edge service.")
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)

                elif resp.status_code == 503:
                    detail = resp.json().get("detail", f"Camera ID {camera_id} stream is currently unavailable.")
                    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)

                elif resp.status_code == 429:
                    detail = resp.json().get("detail", "Viewer limit exceeded for this camera stream.")
                    raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=detail)

                else:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Edge frame server returned unexpected status code: {resp.status_code}",
                    )

        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            logger.warning("Failed to connect to edge frame server at %s: %s", self.base_url, e)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Edge Ingestion Service is currently offline or unreachable. Please verify edge worker is running.",
            )
        except httpx.TimeoutException as e:
            logger.warning("Timeout waiting for snapshot from edge frame server: %s", e)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Timeout waiting for frame from Edge Ingestion Service.",
            )

    async def stream_mjpeg(
        self,
        camera_id: int,
        fps: int = 15,
        quality: int = 75,
        max_frames: int | None = None,
    ) -> AsyncIterator[bytes]:
        """
        Asynchronously proxy an MJPEG multipart video stream from the edge server.
        Decrements active viewers automatically when client disconnects.
        """
        url = f"{self.base_url}/internal/cameras/{camera_id}/stream"
        params: dict[str, Any] = {"fps": fps, "quality": quality}
        if max_frames is not None:
            params["max_frames"] = max_frames

        # Use no read timeout for persistent streaming connection
        client_timeout = httpx.Timeout(connect=self.timeout, read=None, write=self.timeout, pool=self.timeout)

        try:
            async with httpx.AsyncClient(timeout=client_timeout) as client:
                async with client.stream("GET", url, params=params) as response:
                    if response.status_code == 404:
                        detail = (await response.aread()).decode()
                        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail or "Camera not found on edge service.")

                    if response.status_code == 503:
                        detail = (await response.aread()).decode()
                        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail or "Camera stream is offline.")

                    if response.status_code == 429:
                        detail = (await response.aread()).decode()
                        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=detail or "Maximum concurrent viewers reached.")

                    if response.status_code != 200:
                        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Edge stream returned status {response.status_code}")

                    async for chunk in response.aiter_bytes():
                        yield chunk

        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            logger.warning("Cannot connect to edge frame server for MJPEG stream (camera %d): %s", camera_id, e)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Edge Ingestion Service is currently offline or unreachable.",
            )
        except Exception as e:
            logger.debug("MJPEG stream client disconnected for camera %d: %s", camera_id, e)

    async def get_edge_health(self) -> dict[str, Any]:
        """Query telemetry and active viewer counts from edge frame server."""
        url = f"{self.base_url}/internal/health"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    return resp.json()
                return {"status": "degraded", "edge_status_code": resp.status_code}
        except Exception as e:
            logger.debug("Edge health query failed: %s", e)
            return {"status": "unreachable", "error": str(e)}

    def _read_local_webcam_prefs(self) -> dict[str, Any]:
        if not WEBCAM_PREFS_FILE.exists():
            return {
                "consent_granted": False,
                "auto_start_enabled": False,
                "updated_at": None,
                "edge_online": False,
                "webcams": [],
            }
        try:
            data = json.loads(WEBCAM_PREFS_FILE.read_text(encoding="utf-8"))
            consent = bool(data.get("consent_granted", False))
            auto_start = bool(data.get("auto_start_enabled", False)) if consent else False
            return {
                "consent_granted": consent,
                "auto_start_enabled": auto_start,
                "updated_at": data.get("updated_at"),
                "edge_online": False,
                "webcams": [],
            }
        except Exception:
            return {
                "consent_granted": False,
                "auto_start_enabled": False,
                "updated_at": None,
                "edge_online": False,
                "webcams": [],
            }

    def _write_local_webcam_prefs(
        self,
        consent_granted: bool | None = None,
        auto_start_enabled: bool | None = None,
    ) -> dict[str, Any]:
        current = self._read_local_webcam_prefs()
        if consent_granted is not None:
            current["consent_granted"] = bool(consent_granted)
            if not current["consent_granted"]:
                current["auto_start_enabled"] = False
        if auto_start_enabled is not None:
            current["auto_start_enabled"] = (
                bool(auto_start_enabled) if current["consent_granted"] else False
            )
        current["updated_at"] = datetime.now(timezone.utc).isoformat()
        WEBCAM_PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = WEBCAM_PREFS_FILE.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "consent_granted": current["consent_granted"],
                    "auto_start_enabled": current["auto_start_enabled"],
                    "updated_at": current["updated_at"],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        tmp.replace(WEBCAM_PREFS_FILE)
        return current

    async def get_webcam_preferences(self) -> dict[str, Any]:
        """Fetch webcam consent/auto-start state from Edge Frame Server, with local file fallback."""
        url = f"{self.base_url}/internal/webcam/preferences"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    data.setdefault("edge_online", True)
                    return data
        except Exception as e:
            logger.debug("Edge webcam preferences unreachable: %s", e)
        return self._read_local_webcam_prefs()

    async def update_webcam_preferences(
        self,
        consent_granted: bool | None = None,
        auto_start_enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Update webcam consent/auto-start state via Edge Frame Server, or locally if offline."""
        url = f"{self.base_url}/internal/webcam/preferences"
        payload: dict[str, Any] = {}
        if consent_granted is not None:
            payload["consent_granted"] = consent_granted
        if auto_start_enabled is not None:
            payload["auto_start_enabled"] = auto_start_enabled
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    data.setdefault("edge_online", True)
                    return data
        except Exception as e:
            logger.debug("Edge webcam preferences update unreachable: %s", e)
        return self._write_local_webcam_prefs(
            consent_granted=consent_granted,
            auto_start_enabled=auto_start_enabled,
        )

    async def start_camera(
        self,
        camera_id: int,
        grant_consent: bool = False,
        stream_uri: str | None = None,
    ) -> dict[str, Any]:
        """
        Request Edge Ingestion Service to start capture for a specific camera.
        Automatically triggers configuration sync if the camera was just created and not yet loaded by Edge,
        then checks live health briefly to report real stream status.
        """
        url = f"{self.base_url}/internal/cameras/{camera_id}/start"
        payload: dict[str, Any] = {"grant_consent": grant_consent}
        if stream_uri and stream_uri.strip():
            payload["stream_uri"] = stream_uri.strip()

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 404:
                    # Newly registered camera: sync Edge config once and retry
                    await self.trigger_sync()
                    resp = await client.post(url, json=payload)

                if resp.status_code == 200:
                    res_data = resp.json()
                    res_data["edge_online"] = True
                    health_state = await self._poll_camera_health(client, camera_id)
                    if health_state:
                        res_data["connection_status"] = health_state.get("status")
                        res_data["last_error"] = health_state.get("last_error")
                    return res_data

                detail = resp.json().get("detail", f"Edge start failed ({resp.status_code})")
                raise HTTPException(status_code=resp.status_code, detail=detail)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Edge Ingestion Service is offline. Start it with .\\run.ps1 edge.",
            )

    async def _poll_camera_health(
        self,
        client: httpx.AsyncClient,
        camera_id: int,
        attempts: int = 4,
        interval_seconds: float = 0.45,
    ) -> dict[str, Any] | None:
        """Briefly inspect Edge health for a camera right after start to obtain genuine stream status."""
        health_url = f"{self.base_url}/internal/health"
        latest: dict[str, Any] | None = None
        for idx in range(attempts):
            if idx > 0:
                await asyncio.sleep(interval_seconds)
            try:
                resp = await client.get(health_url)
                if resp.status_code != 200:
                    continue
                for cam in resp.json().get("cameras", []):
                    if cam.get("camera_id") == camera_id:
                        latest = cam
                        if cam.get("status") in ("online", "offline", "error", "degraded"):
                            return cam
                        break
            except Exception:
                break
        return latest

    async def test_connection(
        self,
        camera_type: str,
        stream_uri: str | None = None,
        webcam_index: int | None = None,
    ) -> dict[str, Any]:
        """
        Test camera stream connectivity through the Edge Frame Server without storing secrets.
        Falls back to a TCP reachability diagnostic (never faking stream success) when Edge is offline.
        """
        url = f"{self.base_url}/internal/cameras/test-connection"
        safe_target = (
            f"webcam://{webcam_index}"
            if camera_type == "webcam" and webcam_index is not None
            else sanitize_rtsp_url(stream_uri) if stream_uri else None
        )
        payload: dict[str, Any] = {
            "camera_type": camera_type,
            "stream_uri": stream_uri,
            "webcam_index": webcam_index,
        }
        try:
            async with httpx.AsyncClient(timeout=max(self.timeout, 6.0)) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    return {
                        "connected": bool(data.get("connected", False)),
                        "edge_online": True,
                        "status": str(data.get("status") or "offline"),
                        "message": str(data.get("message") or "Connection test finished."),
                        "safe_target": data.get("safe_uri") or safe_target,
                        "resolution": data.get("resolution"),
                    }
                return {
                    "connected": False,
                    "edge_online": True,
                    "status": "error",
                    "message": f"Edge connection probe returned HTTP {resp.status_code}.",
                    "safe_target": safe_target,
                    "resolution": None,
                }
        except (httpx.ConnectError, httpx.ConnectTimeout):
            # Honest fallback when Edge is offline: test TCP socket reachability only for network hosts
            if stream_uri and "://" in stream_uri:
                parsed = urlparse(stream_uri)
                if parsed.hostname:
                    port = parsed.port or (80 if parsed.scheme in ("http", "onvif") else 554)
                    reachable = self._probe_tcp_port(parsed.hostname, port)
                    tcp_note = (
                        f"TCP host {parsed.hostname}:{port} is reachable, but Edge Ingestion Service (127.0.0.1:8001) is offline so video decode cannot run."
                        if reachable
                        else f"Edge Ingestion Service (127.0.0.1:8001) is offline and TCP host {parsed.hostname}:{port} is unreachable."
                    )
                    return {
                        "connected": False,
                        "edge_online": False,
                        "status": "edge_offline",
                        "message": tcp_note,
                        "safe_target": safe_target,
                        "resolution": None,
                    }
            return {
                "connected": False,
                "edge_online": False,
                "status": "edge_offline",
                "message": "Edge Ingestion Service is offline (127.0.0.1:8001). Start it with .\\run.ps1 edge to probe camera feeds.",
                "safe_target": safe_target,
                "resolution": None,
            }
        except httpx.TimeoutException:
            return {
                "connected": False,
                "edge_online": True,
                "status": "offline",
                "message": f"Timed out probing video stream ({safe_target or camera_type}).",
                "safe_target": safe_target,
                "resolution": None,
            }

    @staticmethod
    def _probe_tcp_port(host: str, port: int, timeout: float = 2.0) -> bool:
        """Check TCP reachability for network streams when Edge is offline."""
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    async def stop_camera(self, camera_id: int) -> dict[str, Any]:
        """Request Edge Ingestion Service to immediately stop capture and release VideoCapture."""
        url = f"{self.base_url}/internal/cameras/{camera_id}/stop"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url)
                if resp.status_code == 200:
                    return resp.json()
                detail = resp.json().get("detail", f"Edge stop failed ({resp.status_code})")
                raise HTTPException(status_code=resp.status_code, detail=detail)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Edge Ingestion Service is offline.",
            )

    async def extract_face_embedding(
        self,
        image_bytes: bytes,
        filename: str = "portrait.jpg",
        content_type: str = "image/jpeg",
    ) -> dict[str, Any]:
        """
        Forward an uploaded portrait image to the Edge AI Engine (RetinaFace + AuraFace)
        to detect landmarks, align to 112x112, and extract a genuine 512D L2-normalized embedding.
        Never writes image bytes or raw vectors to disk.
        """
        url = f"{self.base_url}/internal/face/extract-embedding"
        extract_timeout = max(self.timeout, 15.0)
        try:
            async with httpx.AsyncClient(timeout=extract_timeout) as client:
                resp = await client.post(
                    url,
                    content=image_bytes,
                    headers={
                        "Content-Type": content_type or "application/octet-stream",
                        "X-Source-Filename": filename or "portrait.jpg",
                    },
                )
                if resp.status_code == 200:
                    return resp.json()
                try:
                    detail = resp.json().get("detail", f"Face extraction failed ({resp.status_code})")
                except Exception:
                    detail = f"Face extraction failed with status {resp.status_code}"
                raise HTTPException(status_code=resp.status_code, detail=detail)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            logger.warning("Edge AI Engine unreachable for face extraction at %s: %s", self.base_url, e)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Edge AI Engine is offline or unreachable (127.0.0.1:8001). "
                    "Start it via .\\run.ps1 edge to extract genuine AuraFace embeddings."
                ),
            )
        except httpx.TimeoutException as e:
            logger.warning("Timeout during Edge face extraction: %s", e)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Timed out waiting for Edge AI Engine face embedding extraction.",
            )

    async def trigger_sync(self) -> dict[str, Any] | None:
        """Trigger immediate configuration & face-template sync on the Edge service (best-effort)."""
        url = f"{self.base_url}/internal/sync"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url)
                if resp.status_code == 200:
                    return resp.json()
        except Exception as e:
            logger.debug("Best-effort edge sync trigger skipped: %s", e)
        return None


# Global instance
edge_bridge_service = EdgeBridgeService()
