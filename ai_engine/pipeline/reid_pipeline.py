"""
Probabilistic Person Re-Identification (ReID) Pipeline
Uses a lightweight pretrained MobileNetV3-Small spatial backbone (0.93M params, ~41ms CPU)
with multi-part anatomical stripe pooling (head/shoulders, upper torso, lower body, global).
Maintains appearance profiles in memory separately from biometric AuraFace templates.
"""

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn.functional as F
import torchvision.models as models

from ai_engine.config import (
    REID_AMBIGUOUS_THRESHOLD,
    REID_MATCH_THRESHOLD,
    REID_MIN_MARGIN,
)

logger = logging.getLogger(__name__)

REID_INPUT_SIZE = (128, 256)  # (width, height) standard person ReID resolution
REID_MIN_CROP_WIDTH = 36
REID_MIN_CROP_HEIGHT = 48


@dataclass
class EmployeeAppearanceProfile:
    """In-memory multi-part appearance profile for a single face-verified employee."""
    employee_id: str
    employee_name: str | None
    full_embedding: np.ndarray        # 2304D L2-normalized (global + head + torso + lower)
    upper_embedding: np.ndarray       # 1152D L2-normalized (head/shoulders + upper torso)
    sample_count: int = 1
    last_updated_at: float = 0.0
    last_camera_id: int | None = None


@dataclass
class ReIDMatchResult:
    """Structured result of probabilistic appearance matching against employee profiles."""
    matched_employee_id: str | None = None
    employee_name: str | None = None
    similarity: float = 0.0
    second_best_similarity: float = 0.0
    margin: float = 0.0
    classification: str = "unknown"  # 'reid_matched', 'ambiguous', 'unknown', 'insufficient_crop'
    match_scope: str = "full"        # 'full' or 'upper'
    is_probabilistic: bool = True


class PersonReIDPipeline:
    """
    Lightweight CPU-friendly appearance ReID pipeline.

    Important Invariants:
      - Person ReID is strictly probabilistic and MUST NOT overwrite biometric AuraFace templates.
      - Appearance vectors are kept in memory separately from employee_face_embeddings.
      - Conservative thresholding + second-best margin guard prevent false matches when
        multiple employees wear similar clothing.
    """

    def __init__(
        self,
        match_threshold: float = REID_MATCH_THRESHOLD,
        ambiguous_threshold: float = REID_AMBIGUOUS_THRESHOLD,
        min_margin: float = REID_MIN_MARGIN,
        device: str | None = None,
    ):
        self.match_threshold = match_threshold
        self.ambiguous_threshold = ambiguous_threshold
        self.min_margin = min_margin

        if device is not None:
            self.device = torch.device(device)
        elif torch.cuda.is_available():
            self.device = torch.device("cuda")
        else:
            self.device = torch.device("cpu")

        self.backbone: torch.nn.Module | None = None
        self._mean = torch.tensor([0.485, 0.456, 0.406], device=self.device).view(1, 3, 1, 1)
        self._std = torch.tensor([0.229, 0.224, 0.225], device=self.device).view(1, 3, 1, 1)
        self._profiles: dict[str, EmployeeAppearanceProfile] = {}
        self._lock = threading.RLock()
        self._last_latency_ms: float = 0.0
        self._load_model()

    def _load_model(self) -> None:
        try:
            weights = models.MobileNet_V3_Small_Weights.DEFAULT
            model = models.mobilenet_v3_small(weights=weights).features.eval().to(self.device)
            self.backbone = model
            logger.info("Loaded MobileNetV3-Small ReID backbone on %s", self.device)
        except Exception as e:
            logger.warning("ReID backbone unavailable (%s). Person ReID disabled gracefully.", e)
            self.backbone = None

    @property
    def is_ready(self) -> bool:
        return self.backbone is not None

    @property
    def profile_count(self) -> int:
        with self._lock:
            return len(self._profiles)

    @property
    def last_latency_ms(self) -> float:
        return self._last_latency_ms

    def extract_appearance_embeddings(
        self,
        person_crop_bgr: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray] | None:
        """
        Extract (full_embedding_2304d, upper_embedding_1152d) L2-normalized vectors
        from a BGR person bounding-box crop.
        """
        if self.backbone is None or person_crop_bgr is None or person_crop_bgr.size == 0:
            return None

        h, w = person_crop_bgr.shape[:2]
        if w < REID_MIN_CROP_WIDTH or h < REID_MIN_CROP_HEIGHT:
            return None

        start_t = time.perf_counter()
        try:
            resized = cv2.resize(person_crop_bgr, REID_INPUT_SIZE, interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
            tensor = torch.from_numpy(rgb).permute(2, 0, 1).float().div(255.0).unsqueeze(0).to(self.device)
            tensor = (tensor - self._mean) / self._std

            with torch.no_grad():
                feat = self.backbone(tensor)  # (1, 576, 8, 4)
                p_global = F.normalize(feat.mean(dim=(2, 3)), dim=1)
                p_head = F.normalize(feat[:, :, 0:2, :].mean(dim=(2, 3)), dim=1)
                p_torso = F.normalize(feat[:, :, 2:5, :].mean(dim=(2, 3)), dim=1)
                p_lower = F.normalize(feat[:, :, 5:8, :].mean(dim=(2, 3)), dim=1)

                full_vec = F.normalize(torch.cat([p_global, p_head, p_torso, p_lower], dim=1), dim=1)
                upper_vec = F.normalize(torch.cat([p_head, p_torso], dim=1), dim=1)

            return (
                full_vec.squeeze(0).cpu().numpy().astype(np.float32),
                upper_vec.squeeze(0).cpu().numpy().astype(np.float32),
            )
        except Exception as e:
            logger.debug("ReID embedding extraction error: %s", e)
            return None
        finally:
            self._last_latency_ms = (time.perf_counter() - start_t) * 1000.0

    def update_employee_profile(
        self,
        employee_id: str | int,
        person_crop_bgr: np.ndarray,
        employee_name: str | None = None,
        camera_id: int | None = None,
        ema_alpha: float = 0.25,
    ) -> bool:
        """
        Register or EMA-update an employee's in-memory appearance profile after
        genuine face recognition. Never alters biometric face templates.
        """
        vecs = self.extract_appearance_embeddings(person_crop_bgr)
        if vecs is None:
            return False

        full_vec, upper_vec = vecs
        eid = str(employee_id)
        now = time.time()

        with self._lock:
            existing = self._profiles.get(eid)
            if existing is None:
                self._profiles[eid] = EmployeeAppearanceProfile(
                    employee_id=eid,
                    employee_name=employee_name,
                    full_embedding=full_vec,
                    upper_embedding=upper_vec,
                    sample_count=1,
                    last_updated_at=now,
                    last_camera_id=camera_id,
                )
            else:
                # EMA blend with renormalization to absorb slight lighting/angle changes cleanly
                blended_full = (1.0 - ema_alpha) * existing.full_embedding + ema_alpha * full_vec
                fn = float(np.linalg.norm(blended_full))
                if fn > 1e-6:
                    existing.full_embedding = (blended_full / fn).astype(np.float32)

                blended_upper = (1.0 - ema_alpha) * existing.upper_embedding + ema_alpha * upper_vec
                un = float(np.linalg.norm(blended_upper))
                if un > 1e-6:
                    existing.upper_embedding = (blended_upper / un).astype(np.float32)

                if employee_name:
                    existing.employee_name = employee_name
                existing.sample_count += 1
                existing.last_updated_at = now
                if camera_id is not None:
                    existing.last_camera_id = camera_id
        return True

    def sync_active_employees(self, active_employee_ids: set[str]) -> int:
        """Prune appearance profiles for employees no longer active/enrolled."""
        with self._lock:
            to_remove = [eid for eid in self._profiles if eid not in active_employee_ids]
            for eid in to_remove:
                del self._profiles[eid]
            return len(to_remove)

    def clear_profiles(self) -> None:
        with self._lock:
            self._profiles.clear()

    def match_person_crop(
        self,
        person_crop_bgr: np.ndarray,
    ) -> ReIDMatchResult:
        """
        Compare a person crop against stored employee appearance profiles.
        Uses full-body matching for upright full-frame crops and upper-body matching
        when lower body is likely occluded (aspect ratio h/w < 1.35).
        Enforces conservative threshold and top1-vs-top2 separation margin.
        """
        if not self.is_ready:
            return ReIDMatchResult(classification="unknown")

        with self._lock:
            if not self._profiles:
                return ReIDMatchResult(classification="unknown")
            profiles_snapshot = list(self._profiles.values())

        vecs = self.extract_appearance_embeddings(person_crop_bgr)
        if vecs is None:
            return ReIDMatchResult(classification="insufficient_crop")

        full_vec, upper_vec = vecs
        h, w = person_crop_bgr.shape[:2]
        use_upper_only = (h / max(1.0, float(w))) < 1.35
        scope = "upper" if use_upper_only else "full"

        scored: list[tuple[float, EmployeeAppearanceProfile]] = []
        for prof in profiles_snapshot:
            if use_upper_only:
                sim = float(np.dot(upper_vec, prof.upper_embedding))
            else:
                sim = float(np.dot(full_vec, prof.full_embedding))
            scored.append((sim, prof))

        scored.sort(key=lambda item: item[0], reverse=True)
        best_sim, best_prof = scored[0]
        second_sim = scored[1][0] if len(scored) >= 2 else -1.0
        margin = best_sim - second_sim if len(scored) >= 2 else 1.0

        # Slightly higher threshold if comparing upper-body only (fewer distinguishing cues)
        effective_threshold = self.match_threshold + (0.04 if use_upper_only else 0.0)

        if best_sim >= effective_threshold:
            if len(scored) >= 2 and margin < self.min_margin:
                return ReIDMatchResult(
                    matched_employee_id=None,
                    employee_name=None,
                    similarity=best_sim,
                    second_best_similarity=second_sim,
                    margin=margin,
                    classification="ambiguous",
                    match_scope=scope,
                    is_probabilistic=True,
                )
            return ReIDMatchResult(
                matched_employee_id=best_prof.employee_id,
                employee_name=best_prof.employee_name,
                similarity=best_sim,
                second_best_similarity=second_sim if len(scored) >= 2 else 0.0,
                margin=margin,
                classification="reid_matched",
                match_scope=scope,
                is_probabilistic=True,
            )

        classification = "ambiguous" if best_sim >= self.ambiguous_threshold else "unknown"
        return ReIDMatchResult(
            matched_employee_id=None,
            employee_name=None,
            similarity=best_sim,
            second_best_similarity=second_sim if len(scored) >= 2 else 0.0,
            margin=margin,
            classification=classification,
            match_scope=scope,
            is_probabilistic=True,
        )
