"""Unit tests for coordinate normalization, bounding boxes, and image cropping."""

from __future__ import annotations

import pytest
from PIL import Image

from sky_high.capture import crop_to_bbox, remap_bbox_to_crop
from sky_high.dataset.schema import BoundingBox, normalize_bbox, normalize_point


def test_bounding_box_geometry_and_clamp() -> None:
    box = BoundingBox(left=100, top=200, right=140, bottom=240)
    assert box.width == 40
    assert box.height == 40
    assert box.area == 1600
    assert box.center == (120, 220)

    clamped = BoundingBox(left=-10, top=5, right=500, bottom=400).clamp(300, 250)
    assert clamped == BoundingBox(left=0, top=5, right=300, bottom=250)


def test_normalize_point_and_compact_json() -> None:
    pt = normalize_point(960, 540, 1920, 1080)
    assert pt.x == 500
    assert pt.y == 500
    assert pt.to_compact_json() == '{"x": 500, "y": 500}'


def test_normalize_bbox_edge_clamping() -> None:
    box = BoundingBox(left=0, top=0, right=1920, bottom=1080)
    assert normalize_bbox(box, 1920, 1080) == (0, 0, 1000, 1000)


def test_crop_and_remap_preserves_target_coordinates() -> None:
    img = Image.new("RGB", (1920, 1080), color=(20, 20, 20))
    win_box = BoundingBox(left=200, top=100, right=1000, bottom=700)
    cropped, actual_screen_box = crop_to_bbox(img, win_box)

    assert cropped.size == (800, 600)
    assert actual_screen_box == win_box

    abs_button = BoundingBox(left=240, top=140, right=320, bottom=170)
    local_button = remap_bbox_to_crop(abs_button, actual_screen_box)
    assert local_button == BoundingBox(left=40, top=40, right=120, bottom=70)


def test_remap_outside_crop_returns_none() -> None:
    crop_box = BoundingBox(left=200, top=100, right=600, bottom=500)
    far_box = BoundingBox(left=800, top=800, right=900, bottom=900)
    assert remap_bbox_to_crop(far_box, crop_box) is None


def test_invalid_bounding_box_raises() -> None:
    with pytest.raises(ValueError):
        BoundingBox(left=100, top=50, right=90, bottom=100)
