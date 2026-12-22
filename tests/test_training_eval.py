"""Unit tests for training coordinate parser and bounding-box evaluation scorer."""

from __future__ import annotations

from pathlib import Path
import json
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from training.train_unsloth_vision import (
    build_collator_kwargs,
    load_unsloth_samples,
    parse_args,
    parse_predicted_coords,
    score_prediction,
    summarize_eval_results,
)


def test_parse_predicted_coords_variants() -> None:
    assert parse_predicted_coords('{"x": 412, "y": 185}') == (412, 185)
    assert parse_predicted_coords('Output: {"x": 50, "y": 900}') == (50, 900)
    assert parse_predicted_coords("invalid text") is None


def test_score_prediction_inside_and_outside_bbox() -> None:
    hit = score_prediction((120, 220), gt_point=(125, 225), gt_bbox_norm=[100, 200, 150, 250])
    assert hit["valid_json"] is True
    assert hit["in_bbox"] is True

    miss = score_prediction((300, 300), gt_point=(125, 225), gt_bbox_norm=[100, 200, 150, 250])
    assert miss["valid_json"] is True
    assert miss["in_bbox"] is False


def test_load_unsloth_samples_deduplicates_images_and_keeps_app_name(tmp_path: Path) -> None:
    img_dir = tmp_path / "images"
    img_dir.mkdir()
    Image.new("RGB", (64, 64), color=(10, 20, 30)).save(img_dir / "shot.webp")

    jsonl = tmp_path / "train.jsonl"
    records = [
        {
            "id": "s1",
            "app_name": "notepad.exe",
            "target_bbox_norm": [10, 20, 30, 40],
            "messages": [
                {"role": "user", "content": [{"type": "image", "image": "images/shot.webp"}, {"type": "text", "text": "A"}]},
                {"role": "assistant", "content": [{"type": "text", "text": '{"x": 20, "y": 30}'}]},
            ],
        },
        {
            "id": "s2",
            "app_name": "explorer.exe",
            "target_bbox_norm": [50, 60, 70, 80],
            "messages": [
                {"role": "user", "content": [{"type": "image", "image": "images/shot.webp"}, {"type": "text", "text": "B"}]},
                {"role": "assistant", "content": [{"type": "text", "text": '{"x": 60, "y": 70}'}]},
            ],
        },
    ]
    jsonl.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    samples = load_unsloth_samples(jsonl, tmp_path)
    assert len(samples) == 2
    assert samples[0]["app_name"] == "notepad.exe"
    assert samples[1]["app_name"] == "explorer.exe"
    assert samples[0]["messages"][0]["content"][0]["image"] is samples[1]["messages"][0]["content"][0]["image"]


def test_summarize_eval_results_overall_and_per_app() -> None:
    summary = summarize_eval_results(
        [
            {"id": "1", "app_name": "notepad.exe", "prompt": "P1", "gt_point": [10, 10], "pred_point": [15, 15], "valid_json": True, "in_bbox": True, "norm_distance": 10.0},
            {"id": "2", "app_name": "notepad.exe", "prompt": "P2", "gt_point": [20, 20], "pred_point": [50, 20], "valid_json": True, "in_bbox": False, "norm_distance": 30.0},
            {"id": "3", "app_name": "explorer.exe", "prompt": "P3", "gt_point": [100, 100], "pred_point": None, "valid_json": False, "in_bbox": False, "norm_distance": 100.0},
        ],
        top_k_misses=1,
    )
    assert summary["val_samples"] == 3.0
    assert summary["valid_json_pct"] == 66.67
    assert summary["in_bbox_accuracy_pct"] == 33.33
    assert summary["per_app"]["notepad.exe"]["in_bbox_accuracy_pct"] == 50.0
    assert summary["per_app"]["explorer.exe"]["valid_json_pct"] == 0.0
    assert len(summary["worst_misses"]) == 1
    assert summary["worst_misses"][0]["id"] == "3"


def test_build_collator_kwargs_and_parse_args() -> None:
    kwargs = build_collator_kwargs(True)
    assert kwargs["train_on_responses_only"] is True
    assert "<|im_start|>user" in kwargs["instruction_part"]
    assert "<|im_start|>assistant" in kwargs["response_part"]
    assert build_collator_kwargs(False) == {}

    args = parse_args(["--max-steps", "0", "--num-epochs", "3", "--lora-r", "32", "--rslora", "--warmup-ratio", "0.08", "--no-train-on-responses-only"])
    assert args.max_steps == 0
    assert args.num_epochs == 3.0
    assert args.lora_r == 32
    assert args.rslora is True
    assert args.warmup_ratio == 0.08
    assert args.no_train_on_responses_only is True
