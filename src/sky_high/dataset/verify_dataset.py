"""Visual QA overlay renderer and summary verifier for processed coordinate datasets."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw

from sky_high.dataset.schema import ProcessedSample


def render_preview_overlays(
    processed_dir: Path = Path("data/processed"),
    preview_dir: Path = Path("data/preview"),
    max_images: int = 12,
) -> dict[str, object]:
    """Draw normalized [0..1000] bboxes and center crosshairs onto compressed images for QA."""
    processed_dir = Path(processed_dir)
    preview_dir = Path(preview_dir)
    samples_path = processed_dir / "samples.jsonl"
    if not samples_path.exists():
        raise FileNotFoundError(f"Processed samples file not found: {samples_path}")

    samples = [
        ProcessedSample.model_validate_json(line)
        for line in samples_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    preview_dir.mkdir(parents=True, exist_ok=True)

    by_image: dict[str, list[ProcessedSample]] = defaultdict(list)
    app_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()

    for sample in samples:
        by_image[sample.image_path].append(sample)
        app_counts[sample.app_name or "unknown"] += 1
        type_counts[sample.control_type or "unknown"] += 1

    rendered_files: list[str] = []
    for rel_img, group in list(by_image.items())[:max_images]:
        img_path = processed_dir / rel_img
        if not img_path.exists():
            continue
        with Image.open(img_path) as im:
            canvas = im.convert("RGB")
            draw = ImageDraw.Draw(canvas)
            w, h = canvas.size
            for item in group:
                nx1, ny1, nx2, ny2 = item.target_bbox_norm
                x1, y1 = round(nx1 * w / 1000), round(ny1 * h / 1000)
                x2, y2 = round(nx2 * w / 1000), round(ny2 * h / 1000)
                cx = round(item.target_point.x * w / 1000)
                cy = round(item.target_point.y * h / 1000)
                draw.rectangle((x1, y1, x2, y2), outline=(0, 220, 90), width=2)
                draw.line((cx - 6, cy, cx + 6, cy), fill=(255, 50, 50), width=2)
                draw.line((cx, cy - 6, cx, cy + 6), fill=(255, 50, 50), width=2)
            out_path = preview_dir / f"qa_{Path(rel_img).stem}.png"
            canvas.save(out_path, format="PNG")
            rendered_files.append(str(out_path))

    return {
        "total_samples": len(samples),
        "unique_images": len(by_image),
        "previews_rendered": len(rendered_files),
        "apps": dict(app_counts),
        "control_types": dict(type_counts),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify processed Sky High samples with visual overlays.")
    parser.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--preview-dir", type=Path, default=Path("data/preview"))
    parser.add_argument("--max-images", type=int, default=12)
    args = parser.parse_args(list(argv) if argv is not None else None)

    report = render_preview_overlays(
        processed_dir=args.processed_dir,
        preview_dir=args.preview_dir,
        max_images=args.max_images,
    )
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
