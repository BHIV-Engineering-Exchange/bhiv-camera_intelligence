"""
Vendor-Specific RTSP Configuration and URL Resolution Service.

Resolves secure, vendor-aware RTSP streaming configurations for DVR/NVR-attached
camera channels. Supports Hikvision, Dahua, Uniview, Hanwha, ONVIF, and custom RTSP
dialects while preserving secret credential boundaries and existing standalone IP
camera ingestion.
"""

from __future__ import annotations

import json
import logging
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote

logger = logging.getLogger(__name__)

# Allowed placeholders for RTSP path templates
ALLOWED_TEMPLATE_PLACEHOLDERS = {
    "channel",
    "channel_number",
    "channel_token",
    "stream_type",
    "subtype",
    "stream_id",
}

# Supported vendor profiles
SUPPORTED_VENDOR_PROFILES = {
    "hikvision",
    "dahua",
    "uniview",
    "hanwha",
    "onvif",
    "custom_rtsp",
}


# =============================================================================
# Custom Exceptions
# =============================================================================

class RTSPResolverError(Exception):
    """Base exception for all RTSP resolution and configuration errors."""
    pass


class RTSPConfigurationError(RTSPResolverError):
    """Raised when DVR or channel configuration is invalid, inactive, or incompatible."""
    pass


class TemplateValidationError(RTSPConfigurationError):
    """Raised when an RTSP path template is malformed, unsafe, or contains invalid placeholders."""
    pass


class CredentialResolutionError(RTSPResolverError):
    """Raised when a secret reference fails to resolve or is malformed."""
    pass


# =============================================================================
# Stream URL Sanitization & Redaction
# =============================================================================

def sanitize_rtsp_url(uri: str | None) -> str:
    """
    Mask credentials and sensitive query parameters from stream URIs.
    Example:
      'rtsp://admin:SecretPass123@192.168.1.50:554/stream1'
      -> 'rtsp://admin:***@192.168.1.50:554/stream1'
    """
    if not uri or not isinstance(uri, str):
        return ""
    # Mask user:password@
    sanitized = re.sub(r"://([^:/@]+):([^@]+)@", r"://\1:***@", uri)
    # Mask single token user@
    sanitized = re.sub(r"://([^:/@?#]+)@", r"://***@", sanitized)
    # Mask sensitive query parameters
    sanitized = re.sub(
        r"([?&](?:token|access_token|api_key|key|secret|password)=)[^&#]+",
        r"\1***",
        sanitized,
        flags=re.IGNORECASE,
    )
    return sanitized


# =============================================================================
# Resolved RTSP Stream Dataclass
# =============================================================================

@dataclass
class ResolvedRTSPStream:
    """
    Resolved RTSP stream configuration for a DVR/NVR channel.
    `safe_rtsp_url` contains no credentials and is safe for public API responses.
    `connection_uri` contains in-memory credentials for direct stream workers,
    and is strictly redacted in __repr__ and __str__.
    """
    dvr_id: int
    channel_id: int
    camera_code: str
    channel_number: int
    stream_type: str
    vendor_profile: str
    host: str
    rtsp_port: int
    rtsp_path: str
    safe_rtsp_url: str
    connection_uri: str | None = None
    substream_available: bool = True
    has_credential_configured: bool = False
    is_active: bool = True

    def __repr__(self) -> str:
        masked_conn = sanitize_rtsp_url(self.connection_uri) if self.connection_uri else None
        return (
            f"ResolvedRTSPStream(dvr_id={self.dvr_id}, channel_id={self.channel_id}, "
            f"camera_code='{self.camera_code}', channel_number={self.channel_number}, "
            f"stream_type='{self.stream_type}', vendor_profile='{self.vendor_profile}', "
            f"safe_rtsp_url='{self.safe_rtsp_url}', has_credential={self.has_credential_configured}, "
            f"substream_available={self.substream_available}, is_active={self.is_active}, "
            f"connection_uri='{masked_conn}')"
        )

    def __str__(self) -> str:
        return self.__repr__()


# =============================================================================
# Credential Resolvers
# =============================================================================

class CredentialResolver(ABC):
    """Abstract interface for resolving secret references into authentication credentials."""

    @abstractmethod
    def resolve(self, secret_ref: str) -> tuple[str, str] | None:
        """
        Resolve a secret reference pointer into (username, password).
        Returns None if secret_ref is empty or not configured.
        Raises CredentialResolutionError if secret_ref cannot be resolved or is invalid.
        """
        pass


class EnvCredentialResolver(CredentialResolver):
    """
    Default credential resolver that retrieves credentials from environment variables,
    in-memory dictionaries, or custom lookup callables.
    Never exposes raw secrets or passwords in logs or error messages.
    """

    def __init__(
        self,
        credential_map: dict[str, tuple[str, str] | str] | None = None,
        custom_resolver: Callable[[str], tuple[str, str] | None] | None = None,
    ):
        self.credential_map = credential_map or {}
        self.custom_resolver = custom_resolver

    def resolve(self, secret_ref: str | None) -> tuple[str, str] | None:
        if not secret_ref or not str(secret_ref).strip():
            return None

        clean_ref = str(secret_ref).strip()

        # 1. Custom callable resolver
        if self.custom_resolver is not None:
            try:
                res = self.custom_resolver(clean_ref)
                if res is not None:
                    return res
            except Exception as e:
                logger.error("Custom credential resolver failed for reference '%s'", clean_ref)
                raise CredentialResolutionError(
                    f"Failed to resolve credential secret reference '{clean_ref}' via custom resolver: {e}"
                ) from e

        # 2. In-memory dictionary map
        if clean_ref in self.credential_map:
            val = self.credential_map[clean_ref]
            return self._parse_credential_value(clean_ref, val)

        # 3. Dedicated environment variable pair: {REF}_USER / {REF}_PASS
        user_env = os.getenv(f"{clean_ref}_USER") or os.getenv(f"{clean_ref}_USERNAME")
        pass_env = os.getenv(f"{clean_ref}_PASS") or os.getenv(f"{clean_ref}_PASSWORD")
        if user_env is not None and pass_env is not None:
            return (user_env, pass_env)

        # 4. Direct environment variable lookup: {REF}
        direct_val = os.getenv(clean_ref)
        if direct_val is not None:
            return self._parse_credential_value(clean_ref, direct_val)

        # If reference was provided but not found anywhere
        raise CredentialResolutionError(
            f"Failed to resolve credential secret reference '{clean_ref}': reference not found in environment or credential vault."
        )

    def _parse_credential_value(self, ref: str, val: Any) -> tuple[str, str]:
        if isinstance(val, (tuple, list)) and len(val) == 2:
            return (str(val[0]), str(val[1]))

        if isinstance(val, str):
            s = val.strip()
            # Try parsing JSON: {"username": "...", "password": "..."}
            if s.startswith("{") and s.endswith("}"):
                try:
                    parsed = json.loads(s)
                    user = parsed.get("username") or parsed.get("user")
                    pwd = parsed.get("password") or parsed.get("pass")
                    if user is not None and pwd is not None:
                        return (str(user), str(pwd))
                except Exception:
                    pass

            # Try parsing user:password
            if ":" in s:
                parts = s.split(":", 1)
                return (parts[0], parts[1])

        raise CredentialResolutionError(
            f"Failed to parse credential secret reference '{ref}': invalid or malformed credential structure."
        )


# =============================================================================
# RTSP Path Template Validator & Formatter
# =============================================================================

def validate_template_string(template: str) -> None:
    """
    Validate that an RTSP path template is syntactically safe and valid.
    Raises TemplateValidationError if the template fails validation.
    """
    if not template or not isinstance(template, str):
        raise TemplateValidationError("RTSP path template must be a non-empty string.")

    s = template.strip()
    if not s.startswith("/"):
        raise TemplateValidationError("RTSP path template must start with a leading slash '/'.")

    if "://" in s or "@" in s:
        raise TemplateValidationError(
            "RTSP path template cannot specify protocol schemes (e.g. 'rtsp://') or inline credentials ('@'). Provide path and query parameters only."
        )

    if ".." in s or "\\" in s:
        raise TemplateValidationError(
            "RTSP path template cannot contain directory traversal characters ('..' or '\\')."
        )

    placeholders = re.findall(r"\{([^}]+)\}", s)
    for p in placeholders:
        if p not in ALLOWED_TEMPLATE_PLACEHOLDERS:
            raise TemplateValidationError(
                f"Unsupported placeholder '{{{p}}}' in RTSP template. Allowed placeholders: {sorted(list(ALLOWED_TEMPLATE_PLACEHOLDERS))}"
            )


# =============================================================================
# RTSP Resolver Service
# =============================================================================

class RTSPResolver:
    """
    Service for resolving vendor-specific RTSP stream configurations and safe URLs
    for DVR/NVR channels.
    """

    DEFAULT_TEMPLATES = {
        "hikvision": "/Streaming/Channels/{channel_token}",
        "dahua": "/cam/realmonitor?channel={channel}&subtype={subtype}",
        "uniview": "/unicast/c{channel}/s{stream_id}/live",
        "hanwha": "/profile{stream_id}/media.smp?channel={channel}",
        "onvif": "/onvif-media/media.amp?profile=profile_{channel}_{stream_type}",
    }

    def __init__(self, credential_resolver: CredentialResolver | None = None):
        self.credential_resolver = credential_resolver or EnvCredentialResolver()

    def resolve(
        self,
        dvr: Any,
        channel: Any,
        stream_type: str = "mainstream",
    ) -> ResolvedRTSPStream:
        """
        Resolve validated RTSP stream configuration for a DVR camera channel.
        `dvr` and `channel` can be ORM models (DVRDevice, Camera) or objects/dicts with matching attributes.
        """
        # 1. Validate stream_type parameter
        stream_type = str(stream_type).strip().lower()
        if stream_type not in ("mainstream", "substream"):
            raise RTSPConfigurationError(
                f"Invalid stream type '{stream_type}'. Stream type must be 'mainstream' or 'substream'."
            )

        # 2. Extract DVR properties
        dvr_id = getattr(dvr, "id", None) if hasattr(dvr, "id") else dvr.get("id")
        dvr_code = getattr(dvr, "device_code", None) if hasattr(dvr, "device_code") else dvr.get("device_code")
        dvr_is_active = getattr(dvr, "is_active", True) if hasattr(dvr, "is_active") else dvr.get("is_active", True)
        substream_enabled = getattr(dvr, "substream_enabled", True) if hasattr(dvr, "substream_enabled") else dvr.get("substream_enabled", True)
        vendor_profile = getattr(dvr, "vendor_profile", None) if hasattr(dvr, "vendor_profile") else dvr.get("vendor_profile")
        host = getattr(dvr, "host", None) if hasattr(dvr, "host") else dvr.get("host")
        rtsp_port = getattr(dvr, "rtsp_port", 554) if hasattr(dvr, "rtsp_port") else dvr.get("rtsp_port", 554)
        channel_count = getattr(dvr, "channel_count", 16) if hasattr(dvr, "channel_count") else dvr.get("channel_count", 16)
        dvr_template = getattr(dvr, "rtsp_path_template", None) if hasattr(dvr, "rtsp_path_template") else dvr.get("rtsp_path_template")
        secret_ref = getattr(dvr, "credential_secret_ref", None) if hasattr(dvr, "credential_secret_ref") else dvr.get("credential_secret_ref")

        # 3. Extract Channel properties
        channel_id = getattr(channel, "id", None) if hasattr(channel, "id") else channel.get("id")
        camera_code = getattr(channel, "camera_code", None) if hasattr(channel, "camera_code") else channel.get("camera_code")
        channel_number = getattr(channel, "channel_number", None) if hasattr(channel, "channel_number") else channel.get("channel_number")
        channel_is_active = getattr(channel, "is_active", True) if hasattr(channel, "is_active") else channel.get("is_active", True)
        channel_dvr_id = getattr(channel, "dvr_device_id", None) if hasattr(channel, "dvr_device_id") else channel.get("dvr_device_id")

        # 4. Check active status
        if not dvr_is_active:
            raise RTSPConfigurationError(f"DVR device '{dvr_code or dvr_id}' is inactive.")
        if not channel_is_active:
            raise RTSPConfigurationError(f"Camera channel '{camera_code or channel_id}' is inactive.")

        # 5. Check channel ownership
        if channel_dvr_id != dvr_id:
            raise RTSPConfigurationError(
                f"Camera channel '{camera_code}' (parent DVR ID {channel_dvr_id}) does not belong to DVR device ID {dvr_id}."
            )

        # 6. Validate channel number
        if channel_number is None or not isinstance(channel_number, int) or channel_number < 1:
            raise RTSPConfigurationError(
                f"Camera channel '{camera_code}' has invalid channel number: {channel_number}. Must be >= 1."
            )
        if channel_count and channel_number > channel_count:
            raise RTSPConfigurationError(
                f"Camera channel number {channel_number} exceeds DVR capacity ({channel_count} channels)."
            )

        # 7. Validate substream availability
        if stream_type == "substream" and not substream_enabled:
            raise RTSPConfigurationError(
                f"Substream ingestion is disabled for DVR device '{dvr_code or dvr_id}'. Cannot resolve substream RTSP configuration."
            )

        # 8. Validate Host and Port
        clean_host = self._validate_host(host)
        clean_port = self._validate_port(rtsp_port)

        # 9. Validate Vendor Profile & Select Template
        clean_vendor = str(vendor_profile).strip().lower() if vendor_profile else ""
        if clean_vendor not in SUPPORTED_VENDOR_PROFILES:
            raise RTSPConfigurationError(
                f"Unsupported vendor profile '{vendor_profile}'. Supported profiles: {sorted(list(SUPPORTED_VENDOR_PROFILES))}"
            )

        template_str = dvr_template.strip() if dvr_template and str(dvr_template).strip() else None

        if clean_vendor == "custom_rtsp":
            if not template_str:
                raise RTSPConfigurationError(
                    "Vendor profile 'custom_rtsp' requires an explicit rtsp_path_template configuration."
                )
        elif not template_str:
            template_str = self.DEFAULT_TEMPLATES.get(clean_vendor)
            if not template_str:
                raise RTSPConfigurationError(
                    f"No verified RTSP path template available for vendor profile '{clean_vendor}'. Please configure an explicit rtsp_path_template."
                )

        # Validate template syntax and safety
        validate_template_string(template_str)

        # 10. Format RTSP Path
        rtsp_path = self._format_rtsp_path(
            template_str=template_str,
            vendor=clean_vendor,
            channel_number=channel_number,
            stream_type=stream_type,
        )

        # 11. Resolve Credentials
        has_credentials = bool(secret_ref and str(secret_ref).strip())
        credentials = None
        if has_credentials:
            credentials = self.credential_resolver.resolve(secret_ref)

        # 12. Build Safe RTSP URL (never contains credentials)
        safe_rtsp_url = f"rtsp://{clean_host}:{clean_port}{rtsp_path}"

        # 13. Build Connection URI (internal only, masks in repr)
        connection_uri: str | None = None
        if credentials:
            user, pwd = credentials
            encoded_user = quote(user, safe="")
            encoded_pwd = quote(pwd, safe="")
            connection_uri = f"rtsp://{encoded_user}:{encoded_pwd}@{clean_host}:{clean_port}{rtsp_path}"
        else:
            connection_uri = safe_rtsp_url

        return ResolvedRTSPStream(
            dvr_id=dvr_id,
            channel_id=channel_id,
            camera_code=str(camera_code),
            channel_number=channel_number,
            stream_type=stream_type,
            vendor_profile=clean_vendor,
            host=clean_host,
            rtsp_port=clean_port,
            rtsp_path=rtsp_path,
            safe_rtsp_url=safe_rtsp_url,
            connection_uri=connection_uri,
            substream_available=bool(substream_enabled),
            has_credential_configured=bool(credentials is not None),
            is_active=True,
        )

    def _validate_host(self, host: Any) -> str:
        if not host or not isinstance(host, str):
            raise RTSPConfigurationError("DVR host cannot be empty or blank.")
        s = host.strip()
        if not s:
            raise RTSPConfigurationError("DVR host cannot be empty or blank.")
        if "://" in s or "/" in s or "@" in s:
            raise RTSPConfigurationError(
                f"Invalid DVR host '{s}'. Host must be an IP address or hostname without scheme, credentials, or path."
            )
        return s

    def _validate_port(self, port: Any) -> int:
        try:
            p = int(port)
        except (ValueError, TypeError):
            raise RTSPConfigurationError(f"Invalid RTSP port '{port}'. Port must be an integer between 1 and 65535.")
        if p < 1 or p > 65535:
            raise RTSPConfigurationError(f"RTSP port {p} is out of valid range (1-65535).")
        return p

    def _format_rtsp_path(
        self,
        template_str: str,
        vendor: str,
        channel_number: int,
        stream_type: str,
    ) -> str:
        """
        Substitute placeholder values into the RTSP path template according to vendor rules.
        """
        is_substream = (stream_type == "substream")

        # 1. Hikvision Channel Token: (channel_number * 100) + (1 for main, 2 for sub)
        # e.g. Channel 1 Main = 101, Channel 1 Sub = 102, Channel 16 Main = 1601
        channel_token = (channel_number * 100) + (2 if is_substream else 1)

        # 2. Dahua Subtype: 0 for mainstream, 1 for substream
        subtype = 1 if is_substream else 0

        # 3. Stream ID:
        # Uniview uses 0 (main) and 1 (sub)
        # Hanwha uses 1 (main) and 2 (sub)
        if vendor == "hanwha":
            stream_id = 2 if is_substream else 1
        else:
            stream_id = 1 if is_substream else 0

        context = {
            "channel": channel_number,
            "channel_number": channel_number,
            "channel_token": channel_token,
            "stream_type": stream_type,
            "subtype": subtype,
            "stream_id": stream_id,
        }

        try:
            return template_str.format(**context)
        except KeyError as e:
            raise TemplateValidationError(
                f"Missing or unsupported placeholder in template '{template_str}': {e}"
            ) from e


# Convenience singleton resolver and functional interface
default_rtsp_resolver = RTSPResolver()


def resolve_dvr_channel_rtsp(
    dvr: Any,
    channel: Any,
    stream_type: str = "mainstream",
    credential_resolver: CredentialResolver | None = None,
) -> ResolvedRTSPStream:
    """
    Public entrypoint for resolving RTSP stream configuration for a DVR channel.
    """
    if credential_resolver is not None:
        resolver = RTSPResolver(credential_resolver=credential_resolver)
    else:
        resolver = default_rtsp_resolver
    return resolver.resolve(dvr=dvr, channel=channel, stream_type=stream_type)
