"""Unit tests for training coordinate parser and bounding-box evaluation scorer."""

from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from training.train_unsloth_vision import parse_predicted_coords, score_prediction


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
