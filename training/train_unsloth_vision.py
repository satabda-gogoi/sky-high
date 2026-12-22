"""Unsloth Vision QLoRA fine-tuning and coordinate evaluation script for Google Colab.

Usage inside Google Colab (after uploading/unzipping `data/unsloth/`):
    pip install unsloth trl datasets pillow
    python training/train_unsloth_vision.py --data-dir data/unsloth --num-epochs 2
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
import re
from pathlib import Path
from typing import Any

from PIL import Image

_COORD_RE = re.compile(r'"x"\s*:\s*(\d+)\s*,\s*"y"\s*:\s*(\d+)')
_QWEN_INSTRUCTION_PART = "<|im_start|>user\n"
_QWEN_RESPONSE_PART = "<|im_start|>assistant\n"


def load_unsloth_samples(jsonl_path: Path, base_dir: Path) -> list[dict[str, Any]]:
    """Load exported Unsloth JSONL records and hydrate deduplicated RGB PIL Images."""
    samples: list[dict[str, Any]] = []
    img_cache: dict[Path, Image.Image] = {}
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        messages = record["messages"]
        hydrated_messages = []
        for msg in messages:
            new_content = []
            for block in msg["content"]:
                if block.get("type") == "image":
                    img_path = (base_dir / block["image"]).resolve()
                    if img_path not in img_cache:
                        with Image.open(img_path) as im:
                            img_cache[img_path] = im.convert("RGB")
                    new_content.append({"type": "image", "image": img_cache[img_path]})
                else:
                    new_content.append(block)
            hydrated_messages.append({"role": msg["role"], "content": new_content})
        samples.append(
            {
                "id": record.get("id", ""),
                "app_name": record.get("app_name", "unknown") or "unknown",
                "target_bbox_norm": record.get("target_bbox_norm"),
                "messages": hydrated_messages,
            }
        )
    return samples


def parse_predicted_coords(text: str) -> tuple[int, int] | None:
    """Extract normalized (x, y) coordinates from model JSON output."""
    try:
        parsed = json.loads(text.strip())
        if "x" in parsed and "y" in parsed:
            return int(parsed["x"]), int(parsed["y"])
    except Exception:
        pass
    match = _COORD_RE.search(text)
    if match:
        return int(match.group(1)), int(match.group(2))
    return None


def score_prediction(
    pred: tuple[int, int] | None,
    gt_point: tuple[int, int],
    gt_bbox_norm: list[int] | None = None,
) -> dict[str, float | bool]:
    """Check whether predicted [0..1000] point lands inside bbox and measure distance."""
    if pred is None:
        return {"valid_json": False, "in_bbox": False, "norm_distance": 1415.0}
    dist = math.hypot(pred[0] - gt_point[0], pred[1] - gt_point[1])
    in_bbox = False
    if gt_bbox_norm and len(gt_bbox_norm) == 4:
        x1, y1, x2, y2 = gt_bbox_norm
        in_bbox = x1 <= pred[0] <= x2 and y1 <= pred[1] <= y2
    return {"valid_json": True, "in_bbox": in_bbox, "norm_distance": dist}


def _aggregate_scores(records: list[dict[str, Any]]) -> dict[str, float]:
    """Aggregate coordinate evaluation metrics for a slice of scored records."""
    n = len(records)
    if n == 0:
        return {
            "val_samples": 0.0,
            "valid_json_pct": 0.0,
            "in_bbox_accuracy_pct": 0.0,
            "mean_norm_distance": 0.0,
        }
    valid_json = sum(int(bool(r["valid_json"])) for r in records)
    in_bbox = sum(int(bool(r["in_bbox"])) for r in records)
    total_dist = sum(float(r["norm_distance"]) for r in records)
    return {
        "val_samples": float(n),
        "valid_json_pct": round(100.0 * valid_json / n, 2),
        "in_bbox_accuracy_pct": round(100.0 * in_bbox / n, 2),
        "mean_norm_distance": round(total_dist / n, 2),
    }


def summarize_eval_results(records: list[dict[str, Any]], top_k_misses: int = 15) -> dict[str, Any]:
    """Compute overall, per-app, and worst-miss coordinate accuracy metrics."""
    by_app: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_app[str(rec.get("app_name") or "unknown")].append(rec)
    summary: dict[str, Any] = _aggregate_scores(records)
    summary["per_app"] = {app: _aggregate_scores(app_recs) for app, app_recs in sorted(by_app.items())}
    misses = [r for r in records if not r.get("in_bbox")]
    misses.sort(key=lambda r: float(r.get("norm_distance", 0.0)), reverse=True)
    summary["worst_misses"] = [
        {
            "id": r.get("id", ""),
            "app_name": r.get("app_name", "unknown"),
            "prompt": r.get("prompt", ""),
            "gt_point": r.get("gt_point"),
            "pred_point": r.get("pred_point"),
            "norm_distance": round(float(r.get("norm_distance", 0.0)), 2),
        }
        for r in misses[:top_k_misses]
    ]
    return summary


def build_collator_kwargs(train_on_responses_only: bool) -> dict[str, Any]:
    """Build UnslothVisionDataCollator kwargs for response-only loss masking."""
    if not train_on_responses_only:
        return {}
    return {
        "train_on_responses_only": True,
        "instruction_part": _QWEN_INSTRUCTION_PART,
        "response_part": _QWEN_RESPONSE_PART,
    }


def train(
    data_dir: Path,
    model_name: str,
    output_dir: Path,
    max_steps: int,
    num_epochs: float,
    learning_rate: float,
    batch_size: int,
    grad_accum: int,
    lora_r: int,
    lora_alpha: int,
    rslora: bool,
    warmup_ratio: float,
    train_on_responses_only: bool,
) -> None:
    """Run Unsloth FastVisionModel QLoRA SFT on Sky High coordinate data."""
    from unsloth import FastVisionModel, is_bf16_supported  # type: ignore[import-not-found]
    from unsloth.trainer import UnslothVisionDataCollator  # type: ignore[import-not-found]
    from trl import SFTConfig, SFTTrainer  # type: ignore[import-not-found]

    train_data = load_unsloth_samples(data_dir / "train.jsonl", data_dir)
    if not train_data:
        raise RuntimeError(f"No training samples found in {data_dir / 'train.jsonl'}")

    model, tokenizer = FastVisionModel.from_pretrained(
        model_name,
        load_in_4bit=True,
        use_gradient_checkpointing="unsloth",
    )
    model = FastVisionModel.get_peft_model(
        model,
        finetune_vision_layers=True,
        finetune_language_layers=True,
        finetune_attention_modules=True,
        finetune_mlp_modules=True,
        r=lora_r,
        lora_alpha=lora_alpha,
        lora_dropout=0,
        bias="none",
        random_state=42,
        use_rslora=rslora,
        loftq_config=None,
    )

    FastVisionModel.for_training(model)
    collator = UnslothVisionDataCollator(
        model,
        tokenizer,
        **build_collator_kwargs(train_on_responses_only),
    )
    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        data_collator=collator,
        train_dataset=train_data,
        args=SFTConfig(
            per_device_train_batch_size=batch_size,
            gradient_accumulation_steps=grad_accum,
            warmup_ratio=warmup_ratio,
            max_steps=max_steps if max_steps > 0 else -1,
            num_train_epochs=num_epochs,
            learning_rate=learning_rate,
            fp16=not is_bf16_supported(),
            bf16=is_bf16_supported(),
            logging_steps=10,
            output_dir=str(output_dir),
            optim="adamw_8bit",
            weight_decay=0.01,
            lr_scheduler_type="cosine",
            seed=42,
            # Mandatory for Unsloth Vision fine-tuning
            remove_unused_columns=False,
            dataset_text_field="",
            dataset_kwargs={"skip_prepare_dataset": True},
            dataset_num_proc=2,
            max_seq_length=2048,
        ),
    )
    trainer.train()

    lora_dir = output_dir / "lora_adapter"
    model.save_pretrained(str(lora_dir))
    tokenizer.save_pretrained(str(lora_dir))
    print(f"Saved LoRA adapter to {lora_dir}")


def evaluate_val(
    model_path: Path,
    data_dir: Path,
    metrics_out: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic coordinate accuracy evaluation on data/unsloth/val.jsonl."""
    import torch
    from unsloth import FastVisionModel  # type: ignore[import-not-found]

    val_data = load_unsloth_samples(data_dir / "val.jsonl", data_dir)
    if not val_data:
        raise RuntimeError(f"No validation samples found in {data_dir / 'val.jsonl'}")

    model, tokenizer = FastVisionModel.from_pretrained(str(model_path), load_in_4bit=True)
    FastVisionModel.for_inference(model)

    eval_records: list[dict[str, Any]] = []
    with torch.inference_mode():
        for item in val_data:
            gt_coords = parse_predicted_coords(item["messages"][-1]["content"][0]["text"])
            if gt_coords is None:
                continue
            user_messages = item["messages"][:-1]
            input_text = tokenizer.apply_chat_template(user_messages, add_generation_prompt=True)
            pil_img = user_messages[-1]["content"][0]["image"]
            inputs = tokenizer(pil_img, input_text, add_special_tokens=False, return_tensors="pt").to("cuda")
            output_ids = model.generate(**inputs, max_new_tokens=24, do_sample=False, use_cache=True)
            pred_text = tokenizer.decode(output_ids[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True)
            del inputs, output_ids
            pred = parse_predicted_coords(pred_text)
            res = score_prediction(pred, gt_coords, item.get("target_bbox_norm"))
            prompt_blocks = [b["text"] for b in user_messages[-1]["content"] if b.get("type") == "text"]
            res["id"] = item.get("id", "")
            res["app_name"] = item.get("app_name", "unknown")
            res["prompt"] = prompt_blocks[0] if prompt_blocks else ""
            res["gt_point"] = list(gt_coords)
            res["pred_point"] = list(pred) if pred is not None else None
            eval_records.append(res)

    metrics = summarize_eval_results(eval_records)
    print(f"Validation metrics: {metrics}")
    if metrics_out is not None:
        metrics_out.parent.mkdir(parents=True, exist_ok=True)
        metrics_out.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        print(f"Saved validation metrics to {metrics_out}")
    return metrics


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for Unsloth Vision training and evaluation."""
    parser = argparse.ArgumentParser(description="Fine-tune tiny VLM for coordinate-only grounding via Unsloth.")
    parser.add_argument("--data-dir", type=Path, default=Path("data/unsloth"))
    parser.add_argument("--model-name", default="unsloth/Qwen3-VL-2B-Instruct-bnb-4bit")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/sky_high_lora_v3"))
    parser.add_argument("--max-steps", type=int, default=0, help="If > 0, overrides --num-epochs.")
    parser.add_argument("--num-epochs", type=float, default=3.0)
    parser.add_argument("--learning-rate", type=float, default=1.5e-4)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--lora-r", type=int, default=32)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--rslora", action="store_true", help="Enable Rank-Stabilized LoRA scaling.")
    parser.add_argument("--warmup-ratio", type=float, default=0.05)
    parser.add_argument(
        "--no-train-on-responses-only",
        action="store_true",
        help="Disable assistant-only loss masking in UnslothVisionDataCollator.",
    )
    parser.add_argument("--eval-val", action="store_true", help="Evaluate saved adapter on val.jsonl.")
    return parser.parse_args(argv)


def main() -> int:
    args = parse_args()

    if args.eval_val:
        evaluate_val(args.output_dir / "lora_adapter", args.data_dir, metrics_out=args.output_dir / "val_metrics.json")
        return 0

    train(
        data_dir=args.data_dir,
        model_name=args.model_name,
        output_dir=args.output_dir,
        max_steps=args.max_steps,
        num_epochs=args.num_epochs,
        learning_rate=args.learning_rate,
        batch_size=args.batch_size,
        grad_accum=args.grad_accum,
        lora_r=args.lora_r,
        lora_alpha=args.lora_alpha,
        rslora=args.rslora,
        warmup_ratio=args.warmup_ratio,
        train_on_responses_only=not args.no_train_on_responses_only,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
