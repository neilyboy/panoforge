from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class JobStatus(str, Enum):
    DRAFT = "draft"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class StitchStrategy(str, Enum):
    AUTO = "auto"
    SPHERE40 = "sphere40"


class StitchSettings(BaseModel):
    target_width: int = Field(default=8192, ge=2048, le=12288)
    strategy: StitchStrategy = StitchStrategy.AUTO
    hfov: float = Field(default=67.5, ge=20, le=120)
    keep_tiff: bool = False

    @field_validator("target_width")
    @classmethod
    def width_must_be_even(cls, value: int) -> int:
        if value % 2:
            raise ValueError("target_width must be even")
        return value


class FrameInfo(BaseModel):
    filename: str
    width: int | None = None
    height: int | None = None
    used: bool = True
    note: str | None = None


class Job(BaseModel):
    id: str
    name: str
    status: JobStatus = JobStatus.DRAFT
    stage: str = "Created"
    progress: int = 0
    error: str | None = None
    created_at: str
    updated_at: str
    settings: StitchSettings = Field(default_factory=StitchSettings)
    frames: list[FrameInfo] = Field(default_factory=list)
    ignored_files: list[str] = Field(default_factory=list)
    outputs: dict[str, str] = Field(default_factory=dict)
    quality: dict[str, Any] = Field(default_factory=dict)


class JobCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    settings: StitchSettings = Field(default_factory=StitchSettings)


class LuminaUploadRequest(BaseModel):
    base_url: str = Field(min_length=1)
    floorplan_id: str | None = None
    room_id: str | None = None


class LuminaUploadResponse(BaseModel):
    ok: bool
    url: str | None = None
    attached: bool = False
    detail: str | None = None


CaptureMode = Literal["manual", "guided"]
