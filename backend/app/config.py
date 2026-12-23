import os
import json
import re
from enum import StrEnum
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    DEVICE = "device"
    VIEWER = "viewer"
    CAMERA = "camera"


CAMERA_IDS = {"entrance": "cam-entrance-01", "exit": "cam-exit-01"}


class AuthPrincipalConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    role: Role
    token_sha256: SecretStr

    @field_validator("token_sha256")
    @classmethod
    def valid_digest(cls, value):
        import re
        if not re.fullmatch(r"[a-f0-9]{64}", value.get_secret_value()):
            raise ValueError("token_sha256 must be a lowercase SHA-256 hex digest")
        return value


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)
    environment: Literal["development", "test", "production"] = "production"
    pending_entry_timeout_seconds: int = Field(default=300, gt=0)
    tiered_ils: bool = False
    hourly_rate: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    grace_seconds: int = Field(default=0, ge=0)
    auth_principals: tuple[AuthPrincipalConfig, ...] = ()
    timeout_worker_enabled: bool = True
    timeout_check_interval_seconds: float = Field(default=15, gt=0, le=3600)
    reconciliation_sensor_max_age_seconds: int = Field(default=30, gt=0)
    gate_command_ttl_seconds: int = Field(default=30, gt=0, le=300)
    camera_max_bytes: int = Field(default=2_000_000, gt=0, le=10_000_000)
    camera_max_width: int = Field(default=1600, gt=0, le=4096)
    camera_max_height: int = Field(default=1200, gt=0, le=4096)
    camera_mock_enabled: bool = False
    camera_anpr_mode: Literal["DISABLED", "MOCK", "REAL"] | None = None
    camera_anpr_min_confidence: float = Field(default=0.85, gt=0, le=1, allow_inf_nan=False)
    camera_anpr_characters: str = Field(default="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
                                       pattern=r"^[A-Z0-9]{1,36}$")
    camera_anpr_plate_pattern: str = Field(default=r"[A-Z0-9]{4,12}", min_length=1, max_length=250)
    mqtt_enabled: bool = False
    mqtt_host: Literal["127.0.0.1", "localhost", "::1"] = "127.0.0.1"
    mqtt_port: int = Field(default=1883, ge=1, le=65535)
    mqtt_username: str = "parking-backend"
    mqtt_password: SecretStr | None = None
    mqtt_sensor_timeout_seconds: int = Field(default=15, ge=1, le=120)
    mqtt_device_timeout_seconds: int = Field(default=10, ge=1, le=120)
    frontend_origins: tuple[str, ...] = ()
    dashboard_device_mode: Literal["unknown", "simulated", "physical"] = "unknown"

    @property
    def anpr_mode(self) -> str:
        return self.camera_anpr_mode or ("MOCK" if self.camera_mock_enabled else "DISABLED")

    @field_validator("camera_anpr_mode", mode="before")
    @classmethod
    def normalize_anpr_mode(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("camera_anpr_plate_pattern")
    @classmethod
    def valid_plate_pattern(cls, value):
        try:
            re.compile(value, re.ASCII)
        except re.error as error:
            raise ValueError("Invalid ANPR plate pattern") from error
        return value

    @model_validator(mode="after")
    def distinct_principals(self):
        names = [p.name for p in self.auth_principals]
        hashes = [p.token_sha256.get_secret_value() for p in self.auth_principals]
        if len(set(names)) != len(names) or len(set(hashes)) != len(hashes):
            raise ValueError("Principal names and token hashes must be unique")
        if any(p.role == Role.CAMERA and p.name not in CAMERA_IDS.values() for p in self.auth_principals):
            raise ValueError("Camera principal names must match a configured camera identity")
        if self.anpr_mode == "MOCK" and self.environment == "production":
            raise ValueError("Mock ANPR requires a development or test environment")
        if self.mqtt_enabled:
            if self.environment == "production":
                raise ValueError("Phase 4 MQTT requires a development or test environment")
            if not self.mqtt_username.strip() or not self.mqtt_password or not self.mqtt_password.get_secret_value():
                raise ValueError("MQTT requires a username and password")
        return self

    @classmethod
    def from_env(cls):
        return cls(
            environment=os.getenv("PARKING_ENV", "production"),
            pending_entry_timeout_seconds=os.getenv("PARKING_ENTRY_TIMEOUT_SECONDS", "300"),
            tiered_ils=os.getenv("PARKING_TIERED_ILS", "false"),
            hourly_rate=os.getenv("PARKING_HOURLY_RATE") or None,
            grace_seconds=os.getenv("PARKING_GRACE_SECONDS", "0"),
            auth_principals=json.loads(os.getenv("PARKING_AUTH_PRINCIPALS", "[]")),
            timeout_worker_enabled=os.getenv("PARKING_TIMEOUT_WORKER_ENABLED", "true"),
            timeout_check_interval_seconds=os.getenv("PARKING_TIMEOUT_CHECK_INTERVAL_SECONDS", "15"),
            reconciliation_sensor_max_age_seconds=os.getenv("PARKING_RECONCILIATION_SENSOR_MAX_AGE_SECONDS", "30"),
            gate_command_ttl_seconds=os.getenv("PARKING_GATE_COMMAND_TTL_SECONDS", "30"),
            camera_max_bytes=os.getenv("PARKING_CAMERA_MAX_BYTES", "2000000"),
            camera_max_width=os.getenv("PARKING_CAMERA_MAX_WIDTH", "1600"),
            camera_max_height=os.getenv("PARKING_CAMERA_MAX_HEIGHT", "1200"),
            camera_mock_enabled=os.getenv("PARKING_CAMERA_MOCK_ENABLED", "false"),
            camera_anpr_mode=os.getenv("PARKING_CAMERA_ANPR_MODE") or None,
            camera_anpr_min_confidence=os.getenv("PARKING_CAMERA_ANPR_MIN_CONFIDENCE", "0.85"),
            camera_anpr_characters=os.getenv("PARKING_CAMERA_ANPR_CHARACTERS", "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"),
            camera_anpr_plate_pattern=os.getenv("PARKING_CAMERA_ANPR_PLATE_PATTERN", r"[A-Z0-9]{4,12}"),
            mqtt_enabled=os.getenv("PARKING_MQTT_ENABLED", "false"),
            mqtt_host=os.getenv("PARKING_MQTT_HOST", "127.0.0.1"),
            mqtt_port=os.getenv("PARKING_MQTT_PORT", "1883"),
            mqtt_username=os.getenv("PARKING_MQTT_USERNAME", "parking-backend"),
            mqtt_password=os.getenv("PARKING_MQTT_PASSWORD") or None,
            mqtt_sensor_timeout_seconds=os.getenv("PARKING_MQTT_SENSOR_TIMEOUT_SECONDS", "15"),
            mqtt_device_timeout_seconds=os.getenv("PARKING_MQTT_DEVICE_TIMEOUT_SECONDS", "10"),
            frontend_origins=tuple(origin.strip() for origin in
                                   os.getenv("PARKING_FRONTEND_ORIGINS", "").split(",") if origin.strip()),
            dashboard_device_mode=os.getenv("PARKING_DASHBOARD_DEVICE_MODE", "unknown"),
        )
