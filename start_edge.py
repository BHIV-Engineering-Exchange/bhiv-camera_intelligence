import logging
import os
import sys
import time

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("start_edge")

if not os.getenv("EDGE_SERVICE_TOKEN") and not (
    os.getenv("EDGE_SERVICE_EMAIL") and os.getenv("EDGE_SERVICE_PASSWORD")
):
    logger.warning(
        "EDGE_SERVICE_EMAIL / EDGE_SERVICE_PASSWORD (or EDGE_SERVICE_TOKEN) are not set. "
        "Backend API sync will return 401. Use '.\\run.ps1 edge' or '.\\run.ps1 start' to launch with edge authentication."
    )

from ai_engine.pipeline.detector import PersonDetector
from ai_engine.service import EdgeIngestionService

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
