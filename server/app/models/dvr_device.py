from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy import (
    String,
    Boolean,
    DateTime,
    Integer,
    ForeignKey,
    CheckConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.session import Base

if TYPE_CHECKING:
    from app.models.location import Location
    from app.models.camera import Camera


class DVRDevice(Base):
    __tablename__ = "dvr_devices"
    __table_args__ = (
        CheckConstraint(
            "channel_count >= 1 AND channel_count <= 128",
            name="ck_dvr_device_channel_count",
        ),
        CheckConstraint(
            "rtsp_port >= 1 AND rtsp_port <= 65535",
            name="ck_dvr_device_rtsp_port",
        ),
        CheckConstraint(
            "http_port IS NULL OR (http_port >= 1 AND http_port <= 65535)",
            name="ck_dvr_device_http_port",
        ),
        CheckConstraint(
            "vendor_profile IN ('hikvision', 'dahua', 'uniview', 'hanwha', 'custom_rtsp', 'onvif')",
            name="ck_dvr_device_vendor_profile",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    location_id: Mapped[int] = mapped_column(
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    device_code: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    vendor_profile: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default="hikvision"
    )
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    rtsp_port: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="554"
    )
    http_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credential_secret_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    rtsp_path_template: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    channel_count: Mapped[int] = mapped_column(Integer, nullable=False)
    substream_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    location: Mapped["Location"] = relationship(back_populates="dvr_devices")
    cameras: Mapped[list["Camera"]] = relationship(back_populates="dvr_device")
