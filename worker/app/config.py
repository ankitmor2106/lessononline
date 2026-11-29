"""Validated environment settings for the worker."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    anthropic_api_key: str | None = None
    llm_model: str = "claude-sonnet-5-5"
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_language: str | None = None
    glyph_json: Path | None = None
    job_root: Path = Path("/tmp/annotator-jobs")
    job_ttl_hours: int = Field(default=24, ge=1, le=720)
    max_image_mb: int = Field(default=25, ge=1, le=100)
    max_audio_mb: int = Field(default=200, ge=1, le=1000)
    max_audio_minutes: int = Field(default=15, ge=1, le=120)
    fps: int = Field(default=30, ge=1, le=60)
    log_level: str = "INFO"
    tesseract_lang: str = "eng+hin"
    ffmpeg_timeout_seconds: int = Field(default=600, ge=5, le=3600)
    llm_timeout_seconds: int = Field(default=90, ge=5, le=600)
    max_write_speed: float = Field(default=0.55, gt=0.01, le=5.0)

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be a standard logging level")
        return normalized

    @property
    def max_audio_seconds(self) -> float:
        return self.max_audio_minutes * 60.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
