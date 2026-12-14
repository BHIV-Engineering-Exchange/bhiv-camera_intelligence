"""
Persisted Webcam Consent & Auto-Start Preference Store.
Used by EdgeIngestionService to ensure local webcams are never activated
without explicit user consent, and auto-start cleanly once enabled.
"""

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WEBCAM_PREFERENCES_PATH = PROJECT_ROOT / "runs" / "webcam_preferences.json"


class WebcamPreferencesStore:
    """Thread-safe JSON persistence for webcam consent and auto-start preferences."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else DEFAULT_WEBCAM_PREFERENCES_PATH
        self._lock = threading.Lock()

    def load(self) -> dict[str, Any]:
        """Read current preferences, defaulting safely to consent_granted=False."""
        with self._lock:
            if not self.path.exists():
                return {
                    "consent_granted": False,
                    "auto_start_enabled": False,
                    "updated_at": None,
                }
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                consent = bool(data.get("consent_granted", False))
                auto_start = bool(data.get("auto_start_enabled", False)) if consent else False
                return {
                    "consent_granted": consent,
                    "auto_start_enabled": auto_start,
                    "updated_at": data.get("updated_at"),
                }
            except Exception as e:
                logger.warning("Failed to read webcam preferences from %s: %s", self.path, e)
                return {
                    "consent_granted": False,
                    "auto_start_enabled": False,
                    "updated_at": None,
                }

    def save(
        self,
        consent_granted: bool | None = None,
        auto_start_enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Update and persist webcam preferences atomically."""
        with self._lock:
            current = {
                "consent_granted": False,
                "auto_start_enabled": False,
                "updated_at": None,
            }
            if self.path.exists():
                try:
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    current["consent_granted"] = bool(loaded.get("consent_granted", False))
                    current["auto_start_enabled"] = bool(loaded.get("auto_start_enabled", False))
                except Exception:
                    pass

            if consent_granted is not None:
                current["consent_granted"] = bool(consent_granted)
                if not current["consent_granted"]:
                    current["auto_start_enabled"] = False

            if auto_start_enabled is not None:
                if current["consent_granted"]:
                    current["auto_start_enabled"] = bool(auto_start_enabled)
                else:
                    current["auto_start_enabled"] = False

            current["updated_at"] = datetime.now(timezone.utc).isoformat()

            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(current, indent=2), encoding="utf-8")
            tmp_path.replace(self.path)
            return dict(current)
