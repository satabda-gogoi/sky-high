"""Export processed Sky High samples to Unsloth Vision ShareGPT/messages JSONL format."""

from __future__ import annotations

import argparse
import json
import random
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from sky_high.dataset.prompts import SYSTEM_INSTRUCTION
from sky_high.dataset.schema import ProcessedSample


def sample_to_unsloth_message(sample: ProcessedSample, image_rel_path: str) -> dict[str, object]:
    """Format a ProcessedSample as an Unsloth FastVisionModel conversational example."""
    return {
        "id": sample.sample_id,
        "session_id": sample.session_id,
        "app_name": sample.app_name,
        "control_type": sample.control_type,
        "target_bbox_norm": list(sample.target_bbox_norm),
        "messages": [
            {
                "role": "system",
                "content": [{"type": "text", "text": SYSTEM_INSTRUCTION}],
            },
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": image_rel_path},
                    {"type": "text", "text": sample.prompt},
                ],
            },
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": sample.target_point.to_compact_json()},
                ],
            },
        ],
    }


def _cap_repeated_labels(
    samples: list[ProcessedSample],
    max_per_label: int,
    rng: random.Random,
) -> list[ProcessedSample]:
    """Limit overly repetitive (app, control_type, control_name) samples while keeping order."""
    if max_per_label <= 0:
        return samples
    shuffled = list(samples)
    rng.shuffle(shuffled)
    counts: dict[tuple[str, str, str], int] = defaultdict(int)
    kept: list[ProcessedSample] = []
    for sample in shuffled:
        key = (sample.app_name, sample.control_type, sample.control_name)
        if counts[key] < max_per_label:
            counts[key] += 1
            kept.append(sample)
    return kept


def _cap_per_app(
    samples: list[ProcessedSample],
    max_per_app: int,
    rng: random.Random,
) -> list[ProcessedSample]:
    """Balance dominant apps by capping samples per normalized app_name."""
    if max_per_app <= 0:
        return samples
    shuffled = list(samples)
    rng.shuffle(shuffled)
    counts: dict[str, int] = defaultdict(int)
    kept: list[ProcessedSample] = []
    for sample in shuffled:
        key = (sample.app_name or "unknown").strip().lower()
        if counts[key] < max_per_app:
            counts[key] += 1
            kept.append(sample)
    return kept


def export_unsloth_dataset(
    processed_dir: Path = Path("data/processed"),
    export_dir: Path = Path("data/unsloth"),
    val_ratio: float = 0.15,
    seed: int = 42,
    max_per_label: int = 0,
    max_per_app: int = 0,
) -> dict[str, int | str]:
    """Split by session_id to avoid screenshot leakage and export Unsloth JSONL + images."""
    processed_dir = Path(processed_dir)
    export_dir = Path(export_dir)
    samples_path = processed_dir / "samples.jsonl"
    if not samples_path.exists():
        raise FileNotFoundError(f"Processed samples file not found: {samples_path}")

    samples = [
        ProcessedSample.model_validate_json(line)
        for line in samples_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not samples:
        raise RuntimeError("No processed samples available to export.")

    by_session: dict[str, list[ProcessedSample]] = defaultdict(list)
    for sample in samples:
        by_session[sample.session_id].append(sample)

    rng = random.Random(seed)
    session_ids = sorted(by_session.keys())

    if len(session_ids) == 1:
        # Single-session fallback: split samples within that session so val.jsonl is still non-empty
        items = list(by_session[session_ids[0]])
        rng.shuffle(items)
        val_count = max(1, round(len(items) * val_ratio)) if len(items) > 1 else 0
        val_samples = items[:val_count]
        train_samples = items[val_count:]
    else:
        # Stratify session split by each session's primary app_name so all apps appear in val.jsonl
        sessions_by_app: dict[str, list[str]] = defaultdict(list)
        for sid in session_ids:
            primary_app = by_session[sid][0].app_name or "unknown"
            sessions_by_app[primary_app].append(sid)

        val_sessions: set[str] = set()
        for app_sids in sessions_by_app.values():
            rng.shuffle(app_sids)
            if len(app_sids) >= 2:
                n_val = max(1, round(len(app_sids) * val_ratio))
                n_val = min(n_val, len(app_sids) - 1)
                val_sessions.update(app_sids[:n_val])

        if not val_sessions:
            rng.shuffle(session_ids)
            val_sessions.add(session_ids[0])

        train_samples = [s for sid in session_ids if sid not in val_sessions for s in by_session[sid]]
        val_samples = [s for sid in session_ids if sid in val_sessions for s in by_session[sid]]

    train_samples = _cap_repeated_labels(train_samples, max_per_label=max_per_label, rng=rng)
    train_samples = _cap_per_app(train_samples, max_per_app=max_per_app, rng=rng)
    if max_per_label > 0:
        val_cap = max(1, round(max_per_label * val_ratio / max(0.05, 1.0 - val_ratio)))
        val_samples = _cap_repeated_labels(val_samples, max_per_label=val_cap, rng=rng)
    if max_per_app > 0:
        val_app_cap = max(1, round(max_per_app * val_ratio / max(0.05, 1.0 - val_ratio)))
        val_samples = _cap_per_app(val_samples, max_per_app=val_app_cap, rng=rng)

    export_images_dir = export_dir / "images"
    export_images_dir.mkdir(parents=True, exist_ok=True)
    copied: set[str] = set()

    def _write_split(split_samples: list[ProcessedSample], out_file: Path) -> None:
        with out_file.open("w", encoding="utf-8") as fh:
            for sample in split_samples:
                src_img = processed_dir / sample.image_path
                dst_rel = f"images/{Path(sample.image_path).name}"
                if sample.image_path not in copied and src_img.exists():
                    shutil.copy2(src_img, export_dir / dst_rel)
                    copied.add(sample.image_path)
                record = sample_to_unsloth_message(sample, dst_rel)
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    train_path = export_dir / "train.jsonl"
    val_path = export_dir / "val.jsonl"
    _write_split(train_samples, train_path)
    _write_split(val_samples, val_path)

    return {
        "train_samples": len(train_samples),
        "val_samples": len(val_samples),
        "unique_images": len(copied),
        "train_jsonl": str(train_path),
        "val_jsonl": str(val_path),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export processed samples to Unsloth Vision JSONL.")
    parser.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--export-dir", type=Path, default=Path("data/unsloth"))
    parser.add_argument("--val-ratio", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--max-per-label",
        type=int,
        default=0,
        help="Optional cap per (app, control_type, control_name) in train split (0 = unlimited).",
    )
    parser.add_argument(
        "--max-per-app",
        type=int,
        default=0,
        help="Optional cap per app_name in train split so large apps do not dominate (0 = unlimited).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    summary = export_unsloth_dataset(
        processed_dir=args.processed_dir,
        export_dir=args.export_dir,
        val_ratio=args.val_ratio,
        seed=args.seed,
        max_per_label=args.max_per_label,
        max_per_app=args.max_per_app,
    )
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
