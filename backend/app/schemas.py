"""Pydantic request models for the FastAPI routes."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import config

_KEEP_ALIVE_RE = re.compile(r"^(?:-?\d+(?:\.\d+)?|(?:-?\d+(?:\.\d+)?(?:ns|us|µs|μs|ms|s|m|h))+)$")
_UI_THEME_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_model: str | None = Field(default=None, min_length=1, max_length=200)
    num_ctx: int | None = Field(default=None, ge=config.MIN_NUM_CTX, le=config.MAX_NUM_CTX)
    keep_alive: str | None = Field(default=None, min_length=1, max_length=24)
    ui_theme: str | None = Field(default=None, min_length=1, max_length=32)
    romance_category: bool | None = None
    separate_media_rankings: bool | None = None

    @field_validator("ui_theme")
    @classmethod
    def _validate_ui_theme(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip().lower()
        if not _UI_THEME_RE.match(text):
            raise ValueError("ui_theme must be a short lowercase theme id such as editorial or classic")
        return text

    @field_validator("keep_alive")
    @classmethod
    def _validate_keep_alive(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip()
        if not _KEEP_ALIVE_RE.match(text):
            raise ValueError("keep_alive must look like 5m, 30m, 1h, 1h30m, 0, -1, or a number of seconds")
        return text

    @field_validator("default_model")
    @classmethod
    def _validate_model(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip()
        if not text or any(ch in text for ch in "\r\n\t"):
            raise ValueError("Model name must be a short, non-empty string")
        return text


class EntryCreate(BaseModel):
    anilist_id: int | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, max_length=250)
    media_type: str | None = None
    status: str | None = None
    total_units: int | None = Field(default=None, ge=1)
    latest_aired_unit: int | None = Field(default=None, ge=0)
    progress: int = Field(default=0, ge=0)
    user_completed: bool = False
    liked_notes: str | None = None
    disliked_notes: str | None = None
    genres: list[str] | None = None
    cover_image: str | None = None
    next_airing_at: int | None = None
    next_airing_episode: int | None = Field(default=None, ge=1)


class SeasonProgressUpdate(BaseModel):
    anilist_id: int = Field(gt=0)
    progress: int = Field(default=0, ge=0)
    completed: bool = False


class EntryUpdate(BaseModel):
    next_chapter_date: date | None = None
    romance_override: Literal["ROMANCE", "NON_ROMANCE"] | None = None
    progress: int | None = Field(default=None, ge=0)
    user_completed: bool | None = None
    seasons: list[SeasonProgressUpdate] | None = None
    liked_notes: str | None = None
    disliked_notes: str | None = None
    rank_position: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, max_length=250)
    status: str | None = None
    total_units: int | None = Field(default=None, ge=1)
    latest_aired_unit: int | None = Field(default=None, ge=0)
    next_airing_at: int | None = None
    next_airing_episode: int | None = Field(default=None, ge=1)
    cover_image: str | None = None
    genres: list[str] | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    model: str | None = Field(default=None, max_length=200)


class RecommendationRequest(BaseModel):
    model: str | None = Field(default=None, max_length=200)
    media_type: str = Field(default="BOTH", max_length=16)
    prompt: str | None = Field(default=None, max_length=500)


class SwitchModelRequest(BaseModel):
    model: str = Field(min_length=1, max_length=200)


class UnloadRequest(BaseModel):
    model: str | None = Field(default=None, max_length=200)


class ModelPullRequest(BaseModel):
    model: str = Field(min_length=1, max_length=200)


class OnboardingCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_model: str | None = Field(default=None, min_length=1, max_length=200)
    num_ctx: int | None = Field(default=None, ge=config.MIN_NUM_CTX, le=config.MAX_NUM_CTX)

    @field_validator("default_model")
    @classmethod
    def _validate_model(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip()
        if not text or any(ch in text for ch in "\r\n\t"):
            raise ValueError("Model name must be a short, non-empty string")
        return text


class UpdateDismissRequest(BaseModel):
    version: str = Field(min_length=1, max_length=64)


class UpdateInstallRequest(BaseModel):
    version: str | None = Field(default=None, max_length=64)


class TrackingFeatureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["enable", "disable", "decline", "uninstall"]


class MobileFeatureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["enable", "disable"]


class TrackingOpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: int = Field(gt=0)


class TrackingLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: int = Field(gt=0)
    source: str | None = Field(default=None, max_length=32)
    series_url: str = Field(min_length=1, max_length=1000)
    series_title: str | None = Field(default=None, max_length=250)


class TrackingObserveRequest(BaseModel):
    """Loose payload posted by the managed browser subprocess."""

    model_config = ConfigDict(extra="allow")

    session_id: str = Field(min_length=1, max_length=80)
