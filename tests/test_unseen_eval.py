"""Unit tests for Sky High unseen-app evaluator, visual overlay annotations, and HTML reports."""

from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image

from sky_high.capture import EncodedFrame
from sky_high.unseen_eval import (
    StepResult,
    StepSpec,
    build_unseen_scenarios,
    ensure_unseen_web_page,
    execute_step,
    save_step_annotation,
    write_visual_report,
)


def _dummy_jpeg_bytes(w: int = 800, h: int = 600) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color=(35, 55, 85)).save(buf, format="JPEG", quality=80)
    return buf.getvalue()


class _FakeCapturer:
    backend_name = "fake_dxcam"

    def grab_encoded(self, region=None, max_edge=960, quality=75, image_format="jpeg") -> EncodedFrame:
        return EncodedFrame(
            webp_bytes=_dummy_jpeg_bytes(800, 600),
            origin_x=100,
            origin_y=50,
            region_width=800,
            region_height=600,
            encoded_width=800,
            encoded_height=600,
            backend="fake_dxcam:jpg",
        )


class _FakeClient:
    _ws = object()

    def ground(self, prompt: str, webp_bytes: bytes) -> dict[str, object]:
        return {"x": 500, "y": 250, "infer_ms": 215.4}


def test_ensure_unseen_web_page_and_scenarios(tmp_path: Path) -> None:
    page = ensure_unseen_web_page(tmp_path)
    assert page.exists()
    text = page.read_text(encoding="utf-8")
    assert "SkyHigh Unseen Checkout Studio" in text
    assert "Apply Coupon" in text

    scenarios = build_unseen_scenarios()
    assert {"search-open", "charmap", "snipping", "unseen-web", "vscode"}.issubset(scenarios.keys())


def test_execute_step_saves_annotated_image_and_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_001"
    run_dir.mkdir(parents=True, exist_ok=True)
    res = execute_step(
        capturer=_FakeCapturer(),
        client=_FakeClient(),
        scenario_name="unseen-web",
        step_idx=1,
        step=StepSpec(prompt="Click the 'Apply Coupon' button", scope="screen", wait_before_sec=0.0),
        run_dir=run_dir,
        execute=False,
        verify_uia=False,
        overlay_ms=0,
    )
    assert res.norm_x == 500
    assert res.norm_y == 250
    assert res.screen_x == 500
    assert res.screen_y == 200
    assert res.executed is False
    assert (run_dir / res.image_rel).exists()

    report_path = write_visual_report(run_dir, [res], server_url="https://example.trycloudflare.com")
    assert report_path.exists()
    html_text = report_path.read_text(encoding="utf-8")
    assert "Apply Coupon" in html_text
    assert res.image_rel in html_text

    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["total_steps"] == 1
    assert metrics["median_gpu_ms"] == 215.4


def test_save_step_annotation_renders_uia_bbox_and_banner(tmp_path: Path) -> None:
    out_img = tmp_path / "annotated.png"
    save_step_annotation(
        image_bytes=_dummy_jpeg_bytes(640, 480),
        out_path=out_img,
        norm_x=500,
        norm_y=500,
        origin_x=0,
        origin_y=0,
        region_w=640,
        region_h=480,
        prompt="Click 'Copy'",
        screen_x=320,
        screen_y=240,
        total_ms=300.0,
        gpu_ms=200.0,
        uia_info={"name": "Copy", "control_type": "ButtonControl", "bbox": (290, 220, 350, 260)},
        executed=True,
    )
    with Image.open(out_img) as im:
        assert im.width == 640
        assert im.height == 480 + 38
