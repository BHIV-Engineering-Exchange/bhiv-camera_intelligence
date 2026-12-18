import logging
import os
import sys
import time
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("start_edge")


def _load_optional_env_files() -> None:
    """Load optional gitignored .env / ai_engine/.env variables without overriding active env."""
    root = Path(__file__).resolve().parent
    for env_path in (root / "ai_engine" / ".env", root / ".env"):
        if not env_path.is_file():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, val)
        except Exception as exc:
            logger.debug("Could not read optional env file %s: %s", env_path, exc)


_load_optional_env_files()

from ai_engine.pipeline.detector import PersonDetector
from ai_engine.service import EdgeIngestionService

if __name__ == "__main__":
    if not os.getenv("EDGE_SERVICE_TOKEN") and not (
        os.getenv("EDGE_SERVICE_EMAIL") and os.getenv("EDGE_SERVICE_PASSWORD")
    ):
        logger.warning(
            "EDGE_SERVICE_EMAIL / EDGE_SERVICE_PASSWORD (or EDGE_SERVICE_TOKEN) are not set. "
            "Set them in environment variables or gitignored ai_engine/.env for authenticated backend sync."
        )

    print("Initializing Edge Ingestion Service...")

    detector = PersonDetector()
    service = EdgeIngestionService(
        detector=detector,
        enable_periodic_sync=True
    )

    service.register_signal_handlers()
    service.start(sync_config=True)

    print("[OK] Edge Ingestion Service is running.")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping Edge Ingestion Service...")
        service.stop()
        print("[OK] Shutdown complete.")
