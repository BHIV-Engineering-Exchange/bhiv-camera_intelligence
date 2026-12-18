"""
Backend Configuration Synchronizer
Pulls live camera inventory, stream configurations, and workstation polygon zones
from FastAPI backend REST endpoints to keep edge AI pipelines synchronized.
"""

import logging
import math
import os
from typing import Any, Callable
import requests

from ai_engine.stream.camera_config import CameraConfig
from ai_engine.analytics.polygon import PolygonZone
from ai_engine.config import DEFAULT_BACKEND_URL
from ai_engine.utils.security import sanitize_stream_uri

logger = logging.getLogger(__name__)


class BackendConfigClient:
    """
    HTTP client for synchronizing camera and zone configuration from backend API.
    Endpoints consumed:
      - POST /api/v1/auth/login (JWT token issuance)
      - GET /api/v1/cameras (paginated camera registry)
      - GET /api/v1/cameras/{id} (single camera details)
      - GET /api/v1/zones (paginated workstation zones with normalized polygons)
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BACKEND_URL,
        email: str | None = None,
        password: str | None = None,
        auth_token: str | None = None,
        timeout: float = 5.0,
        uri_resolver: Callable[[str | None, dict[str, Any]], str] | dict[str, str] | None = None,
        request_adapter: Callable[[str, str, dict[str, Any] | None, dict[str, Any] | None], dict[str, Any]] | None = None,
        credential_resolver: Any = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.email = email or os.getenv("EDGE_SERVICE_EMAIL")
        self.password = password or os.getenv("EDGE_SERVICE_PASSWORD")
        self.auth_token = auth_token or os.getenv("EDGE_SERVICE_TOKEN")
        self.timeout = timeout
        self.uri_resolver = uri_resolver
        self.request_adapter = request_adapter
        self.credential_resolver = credential_resolver
        self._dvr_cache: dict[int, dict[str, Any]] = {}
        self._last_employee_names: dict[str, str] = {}
        self.last_http_error: str | None = None

    @property
    def last_employee_names(self) -> dict[str, str]:
        return dict(self._last_employee_names)

    def _get_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return headers

    def login(self, email: str | None = None, password: str | None = None) -> bool:
        """Authenticate with backend API and obtain JWT Bearer access token."""
        login_email = email or self.email
        login_password = password or self.password

        if not login_email or not login_password:
            self.last_http_error = (
                "Edge backend credentials missing (set EDGE_SERVICE_EMAIL and EDGE_SERVICE_PASSWORD)."
            )
            logger.debug("No credentials provided for backend login.")
            return False

        url = f"{self.base_url}/api/v1/auth/login"
        payload = {"email": login_email, "password": login_password}

        if self.request_adapter is not None:
            try:
                res = self.request_adapter("POST", url, headers=None, json=payload)
                token = res.get("access_token")
                if token:
                    self.auth_token = token
                    return True
                return False
            except Exception as e:
                logger.error("Mock adapter login failed: %s", e)
                return False

        try:
            resp = requests.post(url, json=payload, timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                self.auth_token = data.get("access_token")
                self.last_http_error = None
                logger.info("Successfully authenticated edge client as '%s'.", login_email)
                return True
            else:
                self.last_http_error = (
                    f"Backend login failed for '{login_email}' (HTTP {resp.status_code}). "
                    "Verify EDGE_SERVICE_EMAIL and EDGE_SERVICE_PASSWORD."
                )
                logger.warning("Backend authentication failed (HTTP %d): %s", resp.status_code, resp.text)
                return False
        except Exception as e:
            self.last_http_error = f"Failed to reach backend auth endpoint {url}: {e}"
            logger.error("Failed to connect to auth endpoint %s: %s", url, e)
            return False

    def _http_get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Perform authenticated GET request with auto-retry on 401/403."""
        url = f"{self.base_url}{path}"

        if self.request_adapter is not None:
            try:
                return self.request_adapter("GET", url, headers=self._get_headers(), json=params)
            except Exception as e:
                logger.error("Request adapter error during GET %s: %s", path, e)
                return None

        if not self.auth_token and self.email and self.password:
            self.login()

        try:
            resp = requests.get(url, headers=self._get_headers(), params=params, timeout=self.timeout)

            # Auto re-login on token expiration or unauthenticated status
            if resp.status_code in (401, 403) and self.email and self.password:
                logger.info("Authentication required or expired (HTTP %d). Attempting re-authentication...", resp.status_code)
                if self.login():
                    resp = requests.get(url, headers=self._get_headers(), params=params, timeout=self.timeout)

            if resp.status_code == 200:
                self.last_http_error = None
                return resp.json()
            else:
                if not self.last_http_error:
                    self.last_http_error = (
                        f"GET {path} failed with HTTP {resp.status_code}. "
                        "Check Edge backend credentials (EDGE_SERVICE_EMAIL / EDGE_SERVICE_PASSWORD)."
                    )
                logger.warning("GET %s returned HTTP %d: %s", path, resp.status_code, resp.text)
                return None
        except Exception as e:
            self.last_http_error = f"Network error during GET {path}: {e}"
            logger.error("Network error during GET %s: %s", path, e)
            return None

    def fetch_dvr_device(self, dvr_id: int) -> dict[str, Any] | None:
        """Fetch DVR/NVR device metadata by ID (cached)."""
        if dvr_id in self._dvr_cache:
            return self._dvr_cache[dvr_id]
        data = self._http_get(f"/api/v1/dvr-devices/{dvr_id}")
        if data:
            self._dvr_cache[dvr_id] = data
            return data
        return None

    def resolve_stream_uri(self, secret_ref: str | None, camera_data: dict[str, Any]) -> str:
        """
        Resolve a camera's physical stream URI from secret manager or environment mapping.
        Supports both standalone IP cameras and DVR/NVR channels.
        Never logs plaintext passwords or tokens.
        """
        # 1. Custom Callable or Dict Resolver (takes precedence if configured)
        if callable(self.uri_resolver):
            return self.uri_resolver(secret_ref, camera_data)
        elif isinstance(self.uri_resolver, dict) and secret_ref:
            if secret_ref in self.uri_resolver:
                return self.uri_resolver[secret_ref]

        # 2. DVR Channel Detection & Vendor-Specific Resolution
        dvr_id = camera_data.get("dvr_device_id")
        channel_number = camera_data.get("channel_number")
        if dvr_id is not None and channel_number is not None:
            try:
                import sys
                from pathlib import Path
                server_path = str(Path(__file__).resolve().parents[2] / "server")
                if server_path not in sys.path:
                    sys.path.insert(0, server_path)

                from app.services.rtsp_resolver import resolve_dvr_channel_rtsp

                dvr_info = camera_data.get("dvr_device") or camera_data.get("dvr")
                if not dvr_info:
                    dvr_info = self.fetch_dvr_device(dvr_id)

                if dvr_info:
                    dvr_dict = dict(dvr_info)
                    if "credential_secret_ref" not in dvr_dict or not dvr_dict["credential_secret_ref"]:
                        dvr_dict["credential_secret_ref"] = secret_ref or camera_data.get("stream_secret_ref")

                    target_stream_type = (
                        camera_data.get("stream_variant")
                        or camera_data.get("metadata", {}).get("stream_type")
                        or "mainstream"
                    )

                    resolved = resolve_dvr_channel_rtsp(
                        dvr=dvr_dict,
                        channel=camera_data,
                        stream_type=target_stream_type,
                        credential_resolver=self.credential_resolver,
                    )
                    return resolved.connection_uri or resolved.safe_rtsp_url
            except Exception as e:
                logger.warning(
                    "Could not resolve DVR RTSP URI via resolver for camera %s (DVR ID %s): %s. Falling back to env lookup.",
                    camera_data.get("camera_code"),
                    dvr_id,
                    e,
                )

        # 3. Environment Variable Resolution (e.g. secret_ref="CAM_01_URI")
        if secret_ref:
            env_val = os.getenv(secret_ref)
            if env_val:
                return env_val

        # 4. Safe direct non-credential references (webcam index, clean URI, or local file path)
        stream_type = camera_data.get("stream_type", "rtsp")
        if secret_ref:
            clean_ref = secret_ref.strip()
            has_inline_creds = (
                "://" in clean_ref and "@" in clean_ref.split("://", 1)[1].split("/", 1)[0]
            )
            if stream_type == "webcam" and clean_ref.isdigit():
                return clean_ref
            if (
                not has_inline_creds
                and clean_ref.lower().startswith(("rtsp://", "http://", "https://", "onvif://"))
            ):
                return clean_ref
            if (
                stream_type == "file"
                and not has_inline_creds
                and "://" not in clean_ref
                and ("/" in clean_ref or "\\" in clean_ref or "." in clean_ref)
            ):
                return clean_ref

        # 5. Fallbacks based on camera code or stream type
        code = camera_data.get("camera_code", "cam")
        env_cam_code = os.getenv(f"RTSP_{code.upper()}_URI")
        if env_cam_code:
            return env_cam_code

        if stream_type == "webcam":
            return "0"
        elif stream_type == "file":
            return f"storage/test_video_{code}.mp4"

        # Safe local mock default
        return f"rtsp://localhost:8554/{code}"

    def fetch_cameras(
        self,
        location_id: int | None = None,
        is_active: bool = True,
        page_size: int = 100,
    ) -> list[CameraConfig]:
        """
        Synchronize registered camera inventory from backend API.
        Handles pagination and returns CameraConfig instances ready for CameraStreamManager.
        """
        cameras: list[CameraConfig] = []
        page = 1

        while True:
            params: dict[str, Any] = {"page": page, "size": page_size}
            if location_id is not None:
                params["location_id"] = location_id
            if is_active is not None:
                params["is_active"] = is_active

            data = self._http_get("/api/v1/cameras", params=params)
            if not data or "items" not in data:
                break

            items = data["items"]
            for c in items:
                try:
                    cid = c["id"]
                    code = c["camera_code"]
                    name = c.get("name", code)
                    loc_id = c["location_id"]
                    role = c.get("camera_role", "general")
                    secret_ref = c.get("stream_secret_ref")
                    active_flag = c.get("is_active", True)
                    dvr_id = c.get("dvr_device_id")
                    channel_num = c.get("channel_number")
                    stream_var = c.get("stream_variant", "mainstream")
                    cam_stream_type = c.get("stream_type", "rtsp")

                    stream_uri = self.resolve_stream_uri(secret_ref, c)

                    config = CameraConfig(
                        camera_id=cid,
                        camera_code=code,
                        name=name,
                        stream_uri=stream_uri,
                        location_id=loc_id,
                        camera_role=role,
                        stream_type=cam_stream_type,
                        is_active=active_flag,
                        dvr_device_id=dvr_id,
                        channel_number=channel_num,
                        stream_variant=stream_var,
                    )
                    cameras.append(config)
                    logger.debug(
                        "Synchronized camera %s (ID %d) at location %d [URI: %s]",
                        code,
                        cid,
                        loc_id,
                        sanitize_stream_uri(stream_uri),
                    )
                except Exception as e:
                    logger.error("Failed to parse camera config from API item %s: %s", c, e)

            total = data.get("total", len(items))
            if len(cameras) >= total or not items:
                break
            page += 1

        logger.info("Successfully synchronized %d cameras from backend API.", len(cameras))
        return cameras

    def fetch_workstation_zones(
        self,
        camera_id: int | None = None,
        location_id: int | None = None,
        is_active: bool = True,
        page_size: int = 100,
    ) -> list[PolygonZone]:
        """
        Synchronize registered workstation zones and polygon geometries.
        Handles pagination and returns PolygonZone instances ready for MultiZoneManager.
        """
        zones: list[PolygonZone] = []
        page = 1

        while True:
            params: dict[str, Any] = {"page": page, "size": page_size}
            if camera_id is not None:
                params["camera_id"] = camera_id
            if location_id is not None:
                params["location_id"] = location_id
            if is_active is not None:
                params["is_active"] = is_active

            data = self._http_get("/api/v1/zones", params=params)
            if not data or "items" not in data:
                break

            items = data["items"]
            for z in items:
                try:
                    zid = z["id"]
                    zcode = z["zone_code"]
                    name = z.get("name", zcode)
                    cid = z["camera_id"]
                    loc_id = z["location_id"]
                    poly_points = z["polygon_points"]
                    inactivity_sec = float(z.get("inactivity_threshold_seconds", 900.0))
                    active_flag = z.get("is_active", True)

                    # Validate polygon format: list of [x, y] tuples
                    polygon_tuple_list = [(float(pt[0]), float(pt[1])) for pt in poly_points]

                    zone = PolygonZone(
                        zone_id=zid,
                        zone_code=zcode,
                        name=name,
                        camera_id=cid,
                        location_id=loc_id,
                        polygon_points=polygon_tuple_list,
                        inactivity_threshold_seconds=inactivity_sec,
                        is_active=active_flag,
                    )
                    zones.append(zone)
                    logger.debug(
                        "Synchronized workstation zone '%s' (ID %d, Cam %d, %d vertices)",
                        zcode,
                        zid,
                        cid,
                        len(polygon_tuple_list),
                    )
                except Exception as e:
                    logger.error("Failed to parse zone from API item %s: %s", z, e)

            total = data.get("total", len(items))
            if len(zones) >= total or not items:
                break
            page += 1

        logger.info("Successfully synchronized %d workstation zones from backend API.", len(zones))
        return zones

    def fetch_face_templates(
        self,
        location_id: int | None = None,
        model_name: str = "auraface_v1_glintr100",
        model_version: str | None = None,
        expected_dim: int = 512,
    ) -> dict[str, list[float]] | None:
        """
        Fetch active enrolled employee face templates from backend edge-sync API.

        Returns:
            - dict[employee_id_str, embedding_512d] on a valid response (including {} if 0 active templates).
            - None if the backend API request fails or returns a malformed response envelope,
              allowing callers to preserve the last valid in-memory template cache.
        """
        params: dict[str, Any] = {}
        if location_id is not None:
            params["location_id"] = location_id
        if model_name:
            params["model_name"] = model_name
        if model_version:
            params["model_version"] = model_version

        data = self._http_get("/api/v1/face-enrollments/edge-sync", params=params or None)
        if not isinstance(data, dict):
            logger.warning("Face template sync failed or returned non-dict payload.")
            return None

        items = data.get("items")
        if not isinstance(items, list):
            logger.warning("Face template sync returned malformed envelope (missing 'items' list).")
            return None

        expected_model_lower = model_name.strip().lower() if model_name else None
        templates: dict[str, list[float]] = {}
        self._last_employee_names = {}
        skipped = 0

        for item in items:
            if not isinstance(item, dict):
                skipped += 1
                continue

            raw_emp_id = item.get("employee_id")
            if isinstance(raw_emp_id, bool) or raw_emp_id is None:
                skipped += 1
                continue
            try:
                emp_id_int = int(raw_emp_id)
                if emp_id_int <= 0:
                    raise ValueError("employee_id must be positive")
            except (TypeError, ValueError):
                skipped += 1
                continue

            # Validate optional activation flags if present
            if item.get("is_active") is False or item.get("is_template") is False:
                skipped += 1
                continue
            emp_status = item.get("enrollment_status")
            if emp_status is not None and str(emp_status).strip().lower() != "enrolled":
                skipped += 1
                continue

            item_model = str(item.get("model_name") or "").strip().lower()
            if expected_model_lower and item_model != expected_model_lower:
                logger.warning(
                    "Skipping face template for employee %d: incompatible model '%s' (expected '%s').",
                    emp_id_int,
                    item.get("model_name"),
                    model_name,
                )
                skipped += 1
                continue

            declared_dim = item.get("embedding_dim")
            if declared_dim is not None:
                if isinstance(declared_dim, bool) or declared_dim != expected_dim:
                    logger.warning(
                        "Skipping face template for employee %d: incompatible embedding_dim %s.",
                        emp_id_int,
                        declared_dim,
                    )
                    skipped += 1
                    continue

            vec = item.get("embedding")
            if not isinstance(vec, (list, tuple)) or len(vec) != expected_dim:
                logger.warning(
                    "Skipping face template for employee %d: invalid vector length.",
                    emp_id_int,
                )
                skipped += 1
                continue

            float_vec: list[float] = []
            norm_sq = 0.0
            valid_vec = True
            for val in vec:
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    valid_vec = False
                    break
                fval = float(val)
                if not math.isfinite(fval):
                    valid_vec = False
                    break
                float_vec.append(fval)
                norm_sq += fval * fval

            if not valid_vec:
                logger.warning(
                    "Skipping face template for employee %d: non-numeric or non-finite embedding.",
                    emp_id_int,
                )
                skipped += 1
                continue

            norm = math.sqrt(norm_sq)
            if not (0.95 <= norm <= 1.05):
                logger.warning(
                    "Skipping face template for employee %d: unnormalized vector (norm=%.4f).",
                    emp_id_int,
                    norm,
                )
                skipped += 1
                continue

            templates[str(emp_id_int)] = float_vec
            emp_name = item.get("employee_name")
            if isinstance(emp_name, str) and emp_name.strip():
                self._last_employee_names[str(emp_id_int)] = emp_name.strip()

        logger.info(
            "Synchronized %d valid employee face templates from backend API (skipped=%d).",
            len(templates),
            skipped,
        )
        return templates

    def sync_all(
        self,
        location_id: int | None = None,
    ) -> tuple[list[CameraConfig], list[PolygonZone]]:
        """Synchronize both cameras and workstation zones in a unified call."""
        cameras = self.fetch_cameras(location_id=location_id)
        zones = self.fetch_workstation_zones(location_id=location_id)
        return cameras, zones
