"""Pydantic data models for raw and processed Windows GUI coordinate samples."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class BoundingBox(BaseModel):
    """Axis-aligned pixel bounding box in screen or image coordinates."""

    left: int
    top: int
    right: int
    bottom: int

    @model_validator(mode="after")
    def _validate_order(self) -> "BoundingBox":
        if self.right < self.left:
            raise ValueError(f"right ({self.right}) must be >= left ({self.left})")
        if self.bottom < self.top:
            raise ValueError(f"bottom ({self.bottom}) must be >= top ({self.top})")
        return self

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def area(self) -> int:
        return self.width * self.height

    @property
    def center(self) -> tuple[int, int]:
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)

    def clamp(self, max_width: int, max_height: int) -> "BoundingBox":
        """Clamp coordinates into [0, max_width] x [0, max_height]."""
        left = max(0, min(self.left, max_width))
        top = max(0, min(self.top, max_height))
        right = max(left, min(self.right, max_width))
        bottom = max(top, min(self.bottom, max_height))
        return BoundingBox(left=left, top=top, right=right, bottom=bottom)

    def translate(self, dx: int, dy: int) -> "BoundingBox":
        """Shift box by (dx, dy)."""
        return BoundingBox(
            left=self.left + dx,
            top=self.top + dy,
            right=self.right + dx,
            bottom=self.bottom + dy,
        )

    def scale(self, scale_x: float, scale_y: float) -> "BoundingBox":
        """Scale box coordinates for resized images."""
        left = round(self.left * scale_x)
        top = round(self.top * scale_y)
        right = max(left, round(self.right * scale_x))
        bottom = max(top, round(self.bottom * scale_y))
        return BoundingBox(left=left, top=top, right=right, bottom=bottom)


def normalize_point(x: int, y: int, img_width: int, img_height: int) -> "NormalizedPoint":
    """Convert pixel coordinates into [0, 1000] integer normalized coordinates."""
    if img_width <= 0 or img_height <= 0:
        raise ValueError(f"Invalid image dimensions: {img_width}x{img_height}")
    x_norm = max(0, min(1000, round(1000 * x / img_width)))
    y_norm = max(0, min(1000, round(1000 * y / img_height)))
    return NormalizedPoint(x=x_norm, y=y_norm)


def normalize_bbox(bbox: BoundingBox, img_width: int, img_height: int) -> tuple[int, int, int, int]:
    """Convert pixel bounding box into [0, 1000] integer normalized tuple."""
    tl = normalize_point(bbox.left, bbox.top, img_width, img_height)
    br = normalize_point(bbox.right, bbox.bottom, img_width, img_height)
    return (tl.x, tl.y, br.x, br.y)


class NormalizedPoint(BaseModel):
    """Normalized [0, 1000] target point for coordinate-only model output."""

    x: int = Field(ge=0, le=1000)
    y: int = Field(ge=0, le=1000)

    def to_compact_json(self) -> str:
        """Return compact JSON string with zero extra reasoning tokens."""
        return json.dumps({"x": self.x, "y": self.y}, separators=(", ", ": "))


class RawSample(BaseModel):
    """Unprocessed sample captured from Windows UIA or interactive recording."""

    sample_id: str
    session_id: str
    timestamp_utc: str
    source_mode: Literal["recorder", "uia_harvester"]
    image_path: str
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    origin_x: int = 0
    origin_y: int = 0
    dpi_scale: float = Field(default=1.0, gt=0.0)
    app_name: str = ""
    window_title: str = ""
    window_bbox: BoundingBox | None = None
    control_name: str = ""
    control_type: str = ""
    automation_id: str = ""
    bbox: BoundingBox
    click_point: tuple[int, int]


class ProcessedSample(BaseModel):
    """Resized/compressed training sample with verified [0, 1000] normalized labels."""

    sample_id: str
    session_id: str
    profile_name: str
    image_path: str
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    file_size_bytes: int = Field(ge=0)
    prompt: str
    target_point: NormalizedPoint
    target_bbox_norm: tuple[int, int, int, int]
    app_name: str = ""
    control_type: str = ""
    control_name: str = ""
