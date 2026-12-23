"""Compression-safe image preprocessor and [0, 1000] coordinate normalizer."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageStat

from sky_high.dataset.prompts import build_prompt
from sky_high.dataset.schema import (
    BoundingBox,
    ProcessedSample,
    RawSample,
    normalize_bbox,
    normalize_point,
)


@dataclass(frozen=True)
class CompressionProfile:
    """Controls image resizing, codec compression, and minimum viable target size."""

    name: str
    max_edge: int
    image_format: str
    quality: int
    min_box_px: int = 8
    roi_crop: bool = False
    roi_size: int = 512


PROFILES: dict[str, CompressionProfile] = {
    "compact_960_webp75": CompressionProfile(
        name="compact_960_webp75",
        max_edge=960,
        image_format="WEBP",
        quality=75,
        min_box_px=8,
    ),
    "compact_768_webp65": CompressionProfile(
        name="compact_768_webp65",
        max_edge=768,
        image_format="WEBP",
        quality=65,
        min_box_px=8,
    ),
    "small_640_jpeg60": CompressionProfile(
        name="small_640_jpeg60",
        max_edge=640,
        image_format="JPEG",
        quality=60,
        min_box_px=8,
    ),
    "roi_512_webp70": CompressionProfile(
        name="roi_512_webp70",
        max_edge=512,
        image_format="WEBP",
        quality=70,
        min_box_px=10,
        roi_crop=True,
        roi_size=512,
    ),
}


def compute_resized_dims(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """Compute aspect-preserving dimensions capped at max_edge."""
    longest = max(width, height)
    if longest <= max_edge:
        return width, height
    scale = max_edge / longest
    return max(1, round(width * scale)), max(1, round(height * scale))


def compute_roi_window(
    center_x: int,
    center_y: int,
    img_width: int,
    img_height: int,
    roi_size: int,
) -> BoundingBox:
    """Compute an image-clamped square RoI crop centered near (center_x, center_y)."""
    crop_w = min(roi_size, img_width)
    crop_h = min(roi_size, img_height)
    left = max(0, min(center_x - crop_w // 2, img_width - crop_w))
    top = max(0, min(center_y - crop_h // 2, img_height - crop_h))
    return BoundingBox(left=left, top=top, right=left + crop_w, bottom=top + crop_h)


def _compute_shift_crop(
    img_width: int,
    img_height: int,
    variant_idx: int,
) -> BoundingBox:
    """Create a deterministic shifted 82% sub-crop to prevent coordinate memorization."""
    crop_w = max(64, round(img_width * 0.82))
    crop_h = max(64, round(img_height * 0.82))
    max_dx = max(0, img_width - crop_w)
    max_dy = max(0, img_height - crop_h)
    # Deterministic corners/offsets across variants
    offsets = (
        (0, 0),
        (max_dx, max_dy),
        (max_dx, 0),
        (0, max_dy),
    )
    dx, dy = offsets[variant_idx % len(offsets)]
    return BoundingBox(left=dx, top=dy, right=dx + crop_w, bottom=dy + crop_h)


def _box_grayscale_stddev(gray_img: Image.Image, box: BoundingBox) -> float:
    """Compute grayscale pixel stddev inside a box to detect blank/unrendered controls."""
    left = max(0, min(gray_img.width - 1, box.left))
    top = max(0, min(gray_img.height - 1, box.top))
    right = max(left + 1, min(gray_img.width, box.right))
    bottom = max(top + 1, min(gray_img.height, box.bottom))
    crop = gray_img.crop((left, top, right, bottom))
    return float(ImageStat.Stat(crop).stddev[0])


def preprocess_dataset(
    raw_dir: Path = Path("data/raw"),
    processed_dir: Path = Path("data/processed"),
    profile_name: str = "compact_768_webp65",
    augment_shifts: int = 0,
    min_box_stddev: float = 0.0,
    min_visible_ratio: float = 0.0,
    drop_ambiguous: bool = False,
) -> dict[str, object]:
    """Convert raw UIA/recorder captures into compressed training images and normalized labels."""
    if profile_name not in PROFILES:
        raise ValueError(f"Unknown profile '{profile_name}'. Choose from: {sorted(PROFILES)}")
    if augment_shifts < 0:
        raise ValueError("augment_shifts must be >= 0")
    if min_box_stddev < 0:
        raise ValueError("min_box_stddev must be >= 0")
    if not 0.0 <= min_visible_ratio <= 1.0:
        raise ValueError("min_visible_ratio must be in [0.0, 1.0]")
    profile = PROFILES[profile_name]

    raw_dir = Path(raw_dir)
    processed_dir = Path(processed_dir)
    records_path = raw_dir / "records.jsonl"
    if not records_path.exists():
        raise FileNotFoundError(f"Raw records file not found: {records_path}")

    out_images_dir = processed_dir / "images"
    out_images_dir.mkdir(parents=True, exist_ok=True)
    out_jsonl = processed_dir / "samples.jsonl"

    ext = "webp" if profile.image_format.upper() == "WEBP" else "jpg"
    shared_image_cache: dict[str, tuple[str, int, int, int, float, float, BoundingBox, Image.Image]] = {}

    kept_with_src: list[tuple[str, ProcessedSample]] = []
    img_vis_counts: dict[str, list[int]] = {}
    dropped_too_small = 0
    dropped_out_of_crop = 0
    dropped_invisible = 0
    missing_images = 0

    for line in records_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = RawSample.model_validate_json(line)
        src_img_path = raw_dir / raw.image_path
        if not src_img_path.exists():
            missing_images += 1
            continue

        if profile.roi_crop:
            with Image.open(src_img_path) as im:
                rgb = im.convert("RGB")
                roi_box = compute_roi_window(
                    raw.click_point[0],
                    raw.click_point[1],
                    rgb.width,
                    rgb.height,
                    profile.roi_size,
                )
                cropped = rgb.crop((roi_box.left, roi_box.top, roi_box.right, roi_box.bottom))
                target_w, target_h = compute_resized_dims(cropped.width, cropped.height, profile.max_edge)
                if (target_w, target_h) != (cropped.width, cropped.height):
                    cropped = cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)
                rel_out_img = f"images/{raw.sample_id}_{profile.name}.{ext}"
                out_img_path = processed_dir / rel_out_img
                cropped.save(out_img_path, format=profile.image_format, quality=profile.quality)
                file_bytes = out_img_path.stat().st_size

            scale_x = target_w / roi_box.width
            scale_y = target_h / roi_box.height
            local_box = raw.bbox.translate(-roi_box.left, -roi_box.top).clamp(roi_box.width, roi_box.height)
            scaled_box = local_box.scale(scale_x, scale_y).clamp(target_w, target_h)
            px = round((raw.click_point[0] - roi_box.left) * scale_x)
            py = round((raw.click_point[1] - roi_box.top) * scale_y)

            if scaled_box.width < profile.min_box_px or scaled_box.height < profile.min_box_px:
                dropped_too_small += 1
                continue

            if min_box_stddev > 0.0:
                vis_counts = img_vis_counts.setdefault(raw.image_path, [0, 0])
                vis_counts[1] += 1
                if _box_grayscale_stddev(cropped.convert("L"), scaled_box) < min_box_stddev:
                    dropped_invisible += 1
                    continue
                vis_counts[0] += 1

            px = max(0, min(target_w, px))
            py = max(0, min(target_h, py))
            kept_with_src.append(
                (
                    raw.image_path,
                    ProcessedSample(
                        sample_id=raw.sample_id,
                        session_id=raw.session_id,
                        profile_name=profile.name,
                        image_path=rel_out_img,
                        image_width=target_w,
                        image_height=target_h,
                        file_size_bytes=file_bytes,
                        prompt=build_prompt(
                            control_name=raw.control_name,
                            control_type=raw.control_type,
                            app_name=raw.app_name,
                            sample_id=raw.sample_id,
                            window_title=raw.window_title,
                        ),
                        target_point=normalize_point(px, py, target_w, target_h),
                        target_bbox_norm=normalize_bbox(scaled_box, target_w, target_h),
                        app_name=raw.app_name,
                        control_type=raw.control_type,
                        control_name=raw.control_name,
                    ),
                )
            )
            continue

        variants = [None] + list(range(augment_shifts))
        for variant in variants:
            suffix = "" if variant is None else f"_shift{variant}"
            cache_key = f"{raw.image_path}:{profile.name}{suffix}"
            if cache_key not in shared_image_cache:
                with Image.open(src_img_path) as im:
                    rgb = im.convert("RGB")
                    orig_w, orig_h = rgb.size
                    if variant is None:
                        crop_box = BoundingBox(left=0, top=0, right=orig_w, bottom=orig_h)
                    else:
                        crop_box = _compute_shift_crop(orig_w, orig_h, variant)
                        rgb = rgb.crop((crop_box.left, crop_box.top, crop_box.right, crop_box.bottom))

                    crop_w, crop_h = rgb.size
                    target_w, target_h = compute_resized_dims(crop_w, crop_h, profile.max_edge)
                    if (target_w, target_h) != (crop_w, crop_h):
                        rgb = rgb.resize((target_w, target_h), Image.Resampling.LANCZOS)
                    rel_out_img = f"images/{Path(raw.image_path).stem}_{profile.name}{suffix}.{ext}"
                    out_img_path = processed_dir / rel_out_img
                    rgb.save(out_img_path, format=profile.image_format, quality=profile.quality)
                    file_bytes = out_img_path.stat().st_size
                    gray_img = rgb.convert("L")
                shared_image_cache[cache_key] = (
                    rel_out_img,
                    target_w,
                    target_h,
                    file_bytes,
                    target_w / crop_w,
                    target_h / crop_h,
                    crop_box,
                    gray_img,
                )

            rel_out_img, target_w, target_h, file_bytes, scale_x, scale_y, crop_box, gray_img = shared_image_cache[
                cache_key
            ]

            # Keep augmented sample only if target box stays fully inside the shifted crop
            if variant is not None and (
                raw.bbox.left < crop_box.left
                or raw.bbox.top < crop_box.top
                or raw.bbox.right > crop_box.right
                or raw.bbox.bottom > crop_box.bottom
            ):
                dropped_out_of_crop += 1
                continue

            local_box = raw.bbox.translate(-crop_box.left, -crop_box.top)
            scaled_box = local_box.scale(scale_x, scale_y).clamp(target_w, target_h)
            if scaled_box.width < profile.min_box_px or scaled_box.height < profile.min_box_px:
                dropped_too_small += 1
                continue

            if min_box_stddev > 0.0:
                is_visible = _box_grayscale_stddev(gray_img, scaled_box) >= min_box_stddev
                if variant is None:
                    vis_counts = img_vis_counts.setdefault(raw.image_path, [0, 0])
                    vis_counts[1] += 1
                    if is_visible:
                        vis_counts[0] += 1
                if not is_visible:
                    dropped_invisible += 1
                    continue

            px = max(0, min(target_w, round((raw.click_point[0] - crop_box.left) * scale_x)))
            py = max(0, min(target_h, round((raw.click_point[1] - crop_box.top) * scale_y)))
            sample_id = f"{raw.sample_id}{suffix}"
            kept_with_src.append(
                (
                    raw.image_path,
                    ProcessedSample(
                        sample_id=sample_id,
                        session_id=raw.session_id,
                        profile_name=profile.name,
                        image_path=rel_out_img,
                        image_width=target_w,
                        image_height=target_h,
                        file_size_bytes=file_bytes,
                        prompt=build_prompt(
                            control_name=raw.control_name,
                            control_type=raw.control_type,
                            app_name=raw.app_name,
                            sample_id=sample_id,
                            window_title=raw.window_title,
                        ),
                        target_point=normalize_point(px, py, target_w, target_h),
                        target_bbox_norm=normalize_bbox(scaled_box, target_w, target_h),
                        app_name=raw.app_name,
                        control_type=raw.control_type,
                        control_name=raw.control_name,
                    ),
                )
            )

    unrendered_sources = (
        {src for src, (vis, tot) in img_vis_counts.items() if tot > 0 and (vis / tot) < min_visible_ratio}
        if min_visible_ratio > 0.0 and min_box_stddev > 0.0
        else set()
    )
    kept = [sample for src, sample in kept_with_src if src not in unrendered_sources]

    dropped_ambiguous = 0
    if drop_ambiguous and kept:
        name_counts: dict[tuple[str, str], int] = {}
        for sample in kept:
            key = (sample.image_path, sample.control_name.strip().lower())
            name_counts[key] = name_counts.get(key, 0) + 1
        filtered: list[ProcessedSample] = []
        for sample in kept:
            key = (sample.image_path, sample.control_name.strip().lower())
            if name_counts.get(key, 0) > 1:
                dropped_ambiguous += 1
            else:
                filtered.append(sample)
        kept = filtered

    kept_img_paths = {sample.image_path for sample in kept}
    for cached in shared_image_cache.values():
        rel_img = cached[0]
        if rel_img not in kept_img_paths:
            orphan = processed_dir / rel_img
            if orphan.exists():
                orphan.unlink()

    with out_jsonl.open("w", encoding="utf-8") as fh:
        for sample in kept:
            fh.write(sample.model_dump_json() + "\n")

    unique_sizes = {s.image_path: s.file_size_bytes for s in kept}
    avg_kb = (sum(unique_sizes.values()) / len(unique_sizes) / 1024.0) if unique_sizes else 0.0
    return {
        "profile": profile.name,
        "kept": len(kept),
        "dropped_too_small": dropped_too_small,
        "dropped_out_of_crop": dropped_out_of_crop,
        "dropped_invisible": dropped_invisible,
        "dropped_ambiguous": dropped_ambiguous,
        "dropped_unrendered_images": len(unrendered_sources),
        "missing_images": missing_images,
        "unique_images": len(unique_sizes),
        "avg_image_kb": round(avg_kb, 2),
        "output_jsonl": str(out_jsonl),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preprocess and compress Sky High dataset samples.")
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    parser.add_argument(
        "--profile",
        default="compact_768_webp65",
        choices=sorted(PROFILES.keys()),
        help="Resize + compression profile.",
    )
    parser.add_argument(
        "--augment-shifts",
        type=int,
        default=0,
        help="Number of shifted sub-crop variants per screenshot (0-4) to prevent coordinate memorization.",
    )
    parser.add_argument(
        "--min-box-stddev",
        type=float,
        default=0.0,
        help="Minimum grayscale pixel stddev inside a target box (0 disables; 3.0 drops blank controls).",
    )
    parser.add_argument(
        "--min-visible-ratio",
        type=float,
        default=0.0,
        help="Drop entire unrendered frames whose visible-box fraction is below this ratio (0 disables).",
    )
    parser.add_argument(
        "--dedup-ambiguous",
        action="store_true",
        help="Drop controls whose normalized name appears more than once in the same processed screenshot.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    stats = preprocess_dataset(
        raw_dir=args.raw_dir,
        processed_dir=args.processed_dir,
        profile_name=args.profile,
        augment_shifts=args.augment_shifts,
        min_box_stddev=args.min_box_stddev,
        min_visible_ratio=args.min_visible_ratio,
        drop_ambiguous=args.dedup_ambiguous,
    )
    print(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
