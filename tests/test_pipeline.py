"""End-to-end tests for compression preprocessing, quality gating, Unsloth export, and QA."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from sky_high.dataset.export_unsloth import export_unsloth_dataset
from sky_high.dataset.preprocessor import preprocess_dataset
from sky_high.dataset.schema import BoundingBox, RawSample
from sky_high.dataset.verify_dataset import render_preview_overlays


def _write_synthetic_raw(raw_dir: Path) -> None:
    images_dir = raw_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    records_path = raw_dir / "records.jsonl"

    samples: list[RawSample] = []
    for sess_idx in range(3):
        sess_id = f"harv_test_{sess_idx}"
        img_rel = f"images/{sess_id}.png"
        Image.new("RGB", (1536, 864), color=(30 + sess_idx * 10, 40, 50)).save(raw_dir / img_rel)

        # Normal-sized File menu button (should survive 2x downscale to 768x432 -> 40x16 px)
        normal_box = BoundingBox(left=40, top=30, right=120, bottom=62)
        samples.append(
            RawSample(
                sample_id=f"{sess_id}_normal",
                session_id=sess_id,
                timestamp_utc="2026-12-21T13:00:00Z",
                source_mode="uia_harvester",
                image_path=img_rel,
                image_width=1536,
                image_height=864,
                app_name="notepad.exe",
                window_title="Untitled - Notepad",
                control_name="File",
                control_type="MenuItemControl",
                bbox=normal_box,
                click_point=normal_box.center,
            )
        )

        # Tiny 10x10 icon (shrinks to 5x5 at 768px -> quality gate must reject!)
        tiny_box = BoundingBox(left=300, top=300, right=310, bottom=310)
        samples.append(
            RawSample(
                sample_id=f"{sess_id}_tiny",
                session_id=sess_id,
                timestamp_utc="2026-12-21T13:00:00Z",
                source_mode="uia_harvester",
                image_path=img_rel,
                image_width=1536,
                image_height=864,
                app_name="notepad.exe",
                window_title="Untitled - Notepad",
                control_name="TinyIcon",
                control_type="ButtonControl",
                bbox=tiny_box,
                click_point=tiny_box.center,
            )
        )

    records_path.write_text("\n".join(s.model_dump_json() for s in samples) + "\n", encoding="utf-8")


def test_preprocess_quality_gate_export_and_preview(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    export_dir = tmp_path / "unsloth"
    preview_dir = tmp_path / "preview"

    _write_synthetic_raw(raw_dir)

    stats = preprocess_dataset(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        profile_name="compact_768_webp65",
    )
    assert stats["kept"] == 3
    assert stats["dropped_too_small"] == 3
    assert stats["unique_images"] == 3

    export_stats = export_unsloth_dataset(
        processed_dir=processed_dir,
        export_dir=export_dir,
        val_ratio=0.34,
        seed=42,
    )
    assert export_stats["train_samples"] == 2
    assert export_stats["val_samples"] == 1

    train_lines = (export_dir / "train.jsonl").read_text(encoding="utf-8").splitlines()
    val_lines = (export_dir / "val.jsonl").read_text(encoding="utf-8").splitlines()
    train_sessions = {json.loads(line)["session_id"] for line in train_lines}
    val_sessions = {json.loads(line)["session_id"] for line in val_lines}
    assert train_sessions.isdisjoint(val_sessions)

    first = json.loads(train_lines[0])
    assert first["messages"][-1]["role"] == "assistant"
    coords = json.loads(first["messages"][-1]["content"][0]["text"])
    assert set(coords.keys()) == {"x", "y"}
    assert 0 <= coords["x"] <= 1000
    assert 0 <= coords["y"] <= 1000

    qa_report = render_preview_overlays(processed_dir=processed_dir, preview_dir=preview_dir)
    assert qa_report["previews_rendered"] == 3
    assert len(list(preview_dir.glob("qa_*.png"))) == 3


def test_roi_crop_preserves_tiny_icons(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    _write_synthetic_raw(raw_dir)

    stats = preprocess_dataset(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        profile_name="roi_512_webp70",
    )
    # In native 512x512 RoI crop, 10x10 icon stays 10x10 px and passes min_box_px=10!
    assert stats["kept"] == 6
    assert stats["dropped_too_small"] == 0


def test_augment_shifts_increases_diverse_views_and_preserves_session_split(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    export_dir = tmp_path / "unsloth"
    _write_synthetic_raw(raw_dir)

    stats = preprocess_dataset(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        profile_name="compact_768_webp65",
        augment_shifts=2,
    )
    # Original (3) + shift0 top-left (3) + shift1 bottom-right (0, since File is at (40,30))
    assert stats["kept"] == 6
    assert stats["dropped_out_of_crop"] == 3
    assert stats["unique_images"] == 6

    export_stats = export_unsloth_dataset(
        processed_dir=processed_dir,
        export_dir=export_dir,
        val_ratio=0.34,
        seed=42,
    )
    assert export_stats["train_samples"] + export_stats["val_samples"] == 6


def test_export_max_per_label_caps_repetitive_controls(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    export_dir = tmp_path / "unsloth"
    images_dir = raw_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    for i in range(6):
        sess = f"sess_{i}"
        rel = f"images/{sess}.png"
        Image.new("RGB", (800, 600), color=(40, 50, 60)).save(raw_dir / rel)
        box = BoundingBox(left=20, top=20, right=100, bottom=60)
        rows.append(
            RawSample(
                sample_id=f"{sess}_tab",
                session_id=sess,
                timestamp_utc="2026-12-21T14:00:00Z",
                source_mode="uia_harvester",
                image_path=rel,
                image_width=800,
                image_height=600,
                app_name="SearchApp.exe",
                control_name="All",
                control_type="TabItemControl",
                bbox=box,
                click_point=box.center,
            )
        )
    (raw_dir / "records.jsonl").write_text("\n".join(r.model_dump_json() for r in rows) + "\n", encoding="utf-8")
    preprocess_dataset(raw_dir=raw_dir, processed_dir=processed_dir, profile_name="compact_768_webp65")
    stats = export_unsloth_dataset(
        processed_dir=processed_dir,
        export_dir=export_dir,
        val_ratio=0.17,
        seed=42,
        max_per_label=2,
    )
    assert stats["train_samples"] == 2
    assert stats["val_samples"] >= 1


def test_visibility_gate_drops_blank_boxes_and_unrendered_frames(tmp_path: Path) -> None:
    from PIL import ImageDraw

    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    (raw_dir / "images").mkdir(parents=True, exist_ok=True)

    # Frame 1: one textured visible box + one solid-flat invisible box (50% visible -> kept frame, drops flat box)
    im1 = Image.new("RGB", (800, 600), color=(20, 20, 20))
    draw = ImageDraw.Draw(im1)
    draw.rectangle((40, 40, 140, 80), fill=(220, 220, 220), outline=(255, 255, 255))
    draw.line((50, 50, 130, 70), fill=(10, 10, 10), width=3)
    im1.save(raw_dir / "images/partial.png")

    # Frame 2: completely flat unrendered frame (0/2 visible -> drops entire frame)
    Image.new("RGB", (800, 600), color=(25, 25, 25)).save(raw_dir / "images/blank.png")

    vis_box = BoundingBox(left=35, top=35, right=145, bottom=85)
    flat_box = BoundingBox(left=400, top=400, right=520, bottom=450)
    samples = [
        RawSample(
            sample_id="p_vis",
            session_id="s_partial",
            timestamp_utc="2026-12-22T06:00:00Z",
            source_mode="uia_harvester",
            image_path="images/partial.png",
            image_width=800,
            image_height=600,
            app_name="explorer.exe",
            control_name="VisibleBtn",
            control_type="ButtonControl",
            bbox=vis_box,
            click_point=vis_box.center,
        ),
        RawSample(
            sample_id="p_flat",
            session_id="s_partial",
            timestamp_utc="2026-12-22T06:00:00Z",
            source_mode="uia_harvester",
            image_path="images/partial.png",
            image_width=800,
            image_height=600,
            app_name="explorer.exe",
            control_name="BlankPane",
            control_type="ListItemControl",
            bbox=flat_box,
            click_point=flat_box.center,
        ),
        RawSample(
            sample_id="b_1",
            session_id="s_blank",
            timestamp_utc="2026-12-22T06:00:01Z",
            source_mode="uia_harvester",
            image_path="images/blank.png",
            image_width=800,
            image_height=600,
            app_name="SearchApp.exe",
            control_name="HiddenTab",
            control_type="TabItemControl",
            bbox=vis_box,
            click_point=vis_box.center,
        ),
    ]
    (raw_dir / "records.jsonl").write_text("\n".join(s.model_dump_json() for s in samples) + "\n", encoding="utf-8")

    stats = preprocess_dataset(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        profile_name="compact_960_webp75",
        min_box_stddev=3.0,
        min_visible_ratio=0.5,
    )
    assert stats["kept"] == 1
    assert stats["dropped_invisible"] == 2
    assert stats["dropped_unrendered_images"] == 1
    assert stats["unique_images"] == 1
    assert not (processed_dir / "images/blank_compact_960_webp75.webp").exists()


def test_dedup_ambiguous_max_per_app_and_sandbox_fixtures(tmp_path: Path) -> None:
    from sky_high.dataset.prompts import friendly_app_name
    from sky_high.dataset.v6_sandbox_pages import ensure_v6_sandbox

    assert friendly_app_name("msedge.exe") == "Microsoft Edge"
    assert friendly_app_name("SystemSettings.exe") == "Windows Settings"
    assert friendly_app_name("ApplicationFrameHost.exe", "Settings") == "Windows Settings"
    assert friendly_app_name("ApplicationFrameHost.exe", "Calculator") == "Calculator"
    assert friendly_app_name("explorer.exe", "Control Panel") == "Control Panel"

    html_pages, ws_dir = ensure_v6_sandbox(tmp_path / "sandbox")
    assert len(html_pages) == 5
    assert all(p.exists() and "SkyHigh" in p.read_text(encoding="utf-8") for p in html_pages)
    assert (ws_dir / "app.py").exists()

    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    export_dir = tmp_path / "unsloth"
    (raw_dir / "images").mkdir(parents=True, exist_ok=True)

    rows: list[RawSample] = []
    # Two sessions for explorer.exe (contains an ambiguous duplicate 'Close' on frame 0 + unique item)
    for idx, (app, name) in enumerate(
        [
            ("explorer.exe", "UniqueFolder"),
            ("explorer.exe", "Close"),
            ("explorer.exe", "Close"),
            ("msedge.exe", "Refresh Data"),
            ("msedge.exe", "New Deployment"),
            ("CalculatorApp.exe", "Equals"),
        ]
    ):
        sess = f"s_{idx if idx != 2 else 1}"
        img_rel = f"images/{sess}.png"
        if not (raw_dir / img_rel).exists():
            Image.new("RGB", (800, 600), color=(45, 55, 65)).save(raw_dir / img_rel)
        box = BoundingBox(left=30 + (idx * 60), top=40, right=85 + (idx * 60), bottom=90)
        rows.append(
            RawSample(
                sample_id=f"id_{idx}",
                session_id=sess,
                timestamp_utc="2026-12-23T12:00:00Z",
                source_mode="uia_harvester",
                image_path=img_rel,
                image_width=800,
                image_height=600,
                app_name=app,
                control_name=name,
                control_type="ButtonControl",
                bbox=box,
                click_point=box.center,
            )
        )
    # Second explorer & edge session so train/val split keeps both
    for idx, app in enumerate(["explorer.exe", "msedge.exe"], start=10):
        sess = f"s_{idx}"
        img_rel = f"images/{sess}.png"
        Image.new("RGB", (800, 600), color=(65, 75, 85)).save(raw_dir / img_rel)
        box = BoundingBox(left=120, top=140, right=220, bottom=190)
        rows.append(
            RawSample(
                sample_id=f"id_{idx}",
                session_id=sess,
                timestamp_utc="2026-12-23T12:00:00Z",
                source_mode="uia_harvester",
                image_path=img_rel,
                image_width=800,
                image_height=600,
                app_name=app,
                control_name=f"Btn_{idx}",
                control_type="ButtonControl",
                bbox=box,
                click_point=box.center,
            )
        )

    (raw_dir / "records.jsonl").write_text("\n".join(r.model_dump_json() for r in rows) + "\n", encoding="utf-8")
    stats = preprocess_dataset(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        profile_name="compact_960_webp75",
        drop_ambiguous=True,
    )
    assert stats["dropped_ambiguous"] == 2
    assert stats["kept"] == 6

    exp = export_unsloth_dataset(
        processed_dir=processed_dir,
        export_dir=export_dir,
        val_ratio=0.25,
        seed=42,
        max_per_app=1,
    )
    assert exp["train_samples"] <= 3
    assert exp["val_samples"] >= 1


def test_v7_taskbar_retagging_icon_prompts_and_sandbox_pages(tmp_path: Path) -> None:
    from sky_high.dataset.collect_batch4_v7 import sanitize_and_seed_raw_v7
    from sky_high.dataset.prompts import build_prompt, friendly_app_name
    from sky_high.dataset.v7_sandbox_pages import ensure_v7_sandbox

    assert friendly_app_name("explorer.exe", "Windows Taskbar") == "Windows Taskbar"
    pages = ensure_v7_sandbox(tmp_path / "v7_sb")
    assert len(pages) == 6
    assert all(p.exists() and "SkyHighV7" in p.read_text(encoding="utf-8") for p in pages)

    # Icon & taskbar prompt formatting returns valid coordinate instructions
    p1 = build_prompt(
        control_name="Calculator - 1 running window",
        control_type="ButtonControl",
        app_name="explorer.exe",
        sample_id="tb_probe_0",
        window_title="Windows Taskbar",
    )
    p2 = build_prompt(
        control_name="Settings",
        control_type="ButtonControl",
        app_name="msedge.exe",
        sample_id="icon_probe_1",
        window_title="SkyHighV7 Webmail",
    )
    assert "Return only normalized [0-1000] JSON coordinates." in p1
    assert "Return only normalized [0-1000] JSON coordinates." in p2

    src = tmp_path / "raw_v6"
    dst = tmp_path / "raw_v7"
    (src / "images").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 480), color=(20, 30, 40)).save(src / "images/a.png")
    box = BoundingBox(left=10, top=10, right=60, bottom=50)
    rows = [
        RawSample(
            sample_id="bad_0",
            session_id="harv_20261221T142117_6fdb5e",
            timestamp_utc="2026-12-21T14:21:17Z",
            source_mode="uia_harvester",
            image_path="images/a.png",
            image_width=640,
            image_height=480,
            app_name="explorer.exe",
            control_name="Manage",
            control_type="ButtonControl",
            bbox=box,
            click_point=box.center,
        ),
        RawSample(
            sample_id="tb_0",
            session_id="harv_20261223T122104_98e084",
            timestamp_utc="2026-12-23T12:21:04Z",
            source_mode="uia_harvester",
            image_path="images/a.png",
            image_width=640,
            image_height=480,
            app_name="opera.exe",
            window_title="Opera",
            control_name="Action Center, New notifications (Off)",
            control_type="ButtonControl",
            bbox=box,
            click_point=box.center,
        ),
    ]
    (src / "records.jsonl").write_text("\n".join(r.model_dump_json() for r in rows) + "\n", encoding="utf-8")

    info = sanitize_and_seed_raw_v7(source_dir=src, target_dir=dst)
    assert info["dropped"] == 1
    assert info["retagged_taskbar"] == 1
    seeded = [RawSample.model_validate_json(l) for l in (dst / "records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(seeded) == 1
    assert seeded[0].app_name == "explorer.exe"
    assert seeded[0].window_title == "Windows Taskbar"
