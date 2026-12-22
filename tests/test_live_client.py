"""Unit tests for low-latency screen encoding, coordinate remapping, and Colab server framing."""

from __future__ import annotations

import io
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sky_high.capture import encode_bgra_or_bgr_webp
from sky_high.live_client import map_norm_to_screen, save_crosshair_preview
from sky_high.protocol import format_grounding_prompt, pack_ws_frame, parse_predicted_coords, unpack_ws_frame


def test_map_norm_to_screen_with_window_offset() -> None:
    sx, sy = map_norm_to_screen(500, 250, origin_x=200, origin_y=100, region_width=1000, region_height=800)
    assert (sx, sy) == (700, 300)

    cx, cy = map_norm_to_screen(1500, -50, origin_x=10, origin_y=20, region_width=500, region_height=400)
    assert (cx, cy) == (510, 20)


def test_ws_frame_roundtrip_and_prompt_formatting() -> None:
    webp_bytes = b"RIFFdemoWEBP"
    packed = pack_ws_frame("Click 'File'", webp_bytes)
    prompt, payload = unpack_ws_frame(packed)
    assert prompt == "Click 'File'"
    assert payload == webp_bytes

    formatted = format_grounding_prompt("Click 'File'")
    assert formatted == "Target: Click 'File'. Return only normalized [0-1000] JSON coordinates."
    already = format_grounding_prompt("Target: Open 'Help'. Return only normalized [0-1000] JSON coordinates.")
    assert already == "Target: Open 'Help'. Return only normalized [0-1000] JSON coordinates."


def test_encode_bgra_or_bgr_webp_and_preview(tmp_path: Path) -> None:
    import numpy as np

    arr = np.zeros((1080, 1920, 4), dtype=np.uint8)
    arr[:, :, 1] = 180
    encoded = encode_bgra_or_bgr_webp(arr, origin_x=100, origin_y=50, max_edge=960, quality=75)
    assert encoded.encoded_width == 960
    assert encoded.encoded_height == 540
    assert encoded.region_width == 1920
    assert encoded.region_height == 1080
    with Image.open(io.BytesIO(encoded.webp_bytes)) as im:
        assert im.size == (960, 540)

    preview = save_crosshair_preview(encoded.webp_bytes, 500, 500, tmp_path / "preview.png", label="ok")
    assert preview.exists()

    jpeg_encoded = encode_bgra_or_bgr_webp(arr, origin_x=0, origin_y=0, max_edge=960, quality=75, image_format="jpeg")
    assert jpeg_encoded.webp_bytes.startswith(b"\xff\xd8\xff")
    assert "jpg" in jpeg_encoded.backend
    with Image.open(io.BytesIO(jpeg_encoded.webp_bytes)) as im_jpg:
        assert im_jpg.size == (960, 540)


def test_parse_predicted_coords_clamps_bounds() -> None:
    assert parse_predicted_coords('{"x": 1200, "y": -5}') == (1000, 0)
    assert parse_predicted_coords('Result: {"x": 321, "y": 654}') == (321, 654)
    assert parse_predicted_coords("not coords") is None
