"""Unsloth Vision QLoRA fine-tuning and coordinate evaluation script for Google Colab.

Usage inside Google Colab (after uploading/unzipping `data/unsloth/`):
    pip install unsloth trl datasets pillow
    python training/train_unsloth_vision.py --data-dir data/unsloth --max-steps 120
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any

from PIL import Image

_COORD_RE = re.compile(r'"x"\s*:\s*(\d+)\s*,\s*"y"\s*:\s*(\d+)')


def load_unsloth_samples(jsonl_path: Path, base_dir: Path) -> list[dict[str, Any]]:
    """Load exported Unsloth JSONL records and hydrate PIL Image objects."""
    samples: list[dict[str, Any]] = []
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
                    img_path = base_dir / block["image"]
                    with Image.open(img_path) as im:
                        new_content.append({"type": "image", "image": im.convert("RGB")})
                else:
                    new_content.append(block)
            hydrated_messages.append({"role": msg["role"], "content": new_content})
        samples.append(
            {
                "id": record.get("id", ""),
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


def train(
    data_dir: Path,
    model_name: str,
    output_dir: Path,
    max_steps: int,
    learning_rate: float,
    batch_size: int,
    grad_accum: int,
) -> None:
    """Run Unsloth FastVisionModel QLoRA SFT on Sky High coordinate data."""
    from trl import SFTConfig, SFTTrainer  # type: ignore[import-not-found]
    from unsloth import FastVisionModel, is_bf16_supported  # type: ignore[import-not-found]
    from unsloth.trainer import UnslothVisionDataCollator  # type: ignore[import-not-found]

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
        r=16,
        lora_alpha=16,
        lora_dropout=0,
        bias="none",
        random_state=42,
        use_rslora=False,
        loftq_config=None,
    )

    FastVisionModel.for_training(model)
    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        data_collator=UnslothVisionDataCollator(model, tokenizer),
        train_dataset=train_data,
        args=SFTConfig(
            per_device_train_batch_size=batch_size,
            gradient_accumulation_steps=grad_accum,
            warmup_steps=5,
            max_steps=max_steps,
            learning_rate=learning_rate,
            fp16=not is_bf16_supported(),
            bf16=is_bf16_supported(),
            logging_steps=5,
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


def evaluate_val(model_path: Path, data_dir: Path) -> dict[str, float]:
    """Run coordinate accuracy evaluation on data/unsloth/val.jsonl."""
    from unsloth import FastVisionModel  # type: ignore[import-not-found]

    val_data = load_unsloth_samples(data_dir / "val.jsonl", data_dir)
    if not val_data:
        raise RuntimeError(f"No validation samples found in {data_dir / 'val.jsonl'}")

    model, tokenizer = FastVisionModel.from_pretrained(str(model_path), load_in_4bit=True)
    FastVisionModel.for_inference(model)

    valid_json = 0
    in_bbox = 0
    total_dist = 0.0
    for item in val_data:
        gt_coords = parse_predicted_coords(item["messages"][-1]["content"][0]["text"])
        if gt_coords is None:
            continue
        user_messages = item["messages"][:-1]
        input_text = tokenizer.apply_chat_template(user_messages, add_generation_prompt=True)
        pil_img = user_messages[-1]["content"][0]["image"]
        inputs = tokenizer(pil_img, input_text, add_special_tokens=False, return_tensors="pt").to("cuda")
        output_ids = model.generate(**inputs, max_new_tokens=24, use_cache=True)
        pred_text = tokenizer.decode(output_ids[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True)
        pred = parse_predicted_coords(pred_text)
        res = score_prediction(pred, gt_coords, item.get("target_bbox_norm"))
        valid_json += int(bool(res["valid_json"]))
        in_bbox += int(bool(res["in_bbox"]))
        total_dist += float(res["norm_distance"])

    n = len(val_data)
    metrics = {
        "val_samples": float(n),
        "valid_json_pct": round(100.0 * valid_json / n, 2),
        "in_bbox_accuracy_pct": round(100.0 * in_bbox / n, 2),
        "mean_norm_distance": round(total_dist / n, 2),
    }
    print(f"Validation metrics: {metrics}")
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="Fine-tune tiny VLM for coordinate-only grounding via Unsloth.")
    parser.add_argument("--data-dir", type=Path, default=Path("data/unsloth"))
    parser.add_argument("--model-name", default="unsloth/Qwen2.5-VL-3B-Instruct-bnb-4bit")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/sky_high_lora"))
    parser.add_argument("--max-steps", type=int, default=120)
    parser.add_argument("--learning-rate", type=float, default=2e-4)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--eval-val", action="store_true", help="Evaluate saved adapter on val.jsonl.")
    args = parser.parse_args()

    if args.eval_val:
        evaluate_val(args.output_dir / "lora_adapter", args.data_dir)
        return 0

    train(
        data_dir=args.data_dir,
        model_name=args.model_name,
        output_dir=args.output_dir,
        max_steps=args.max_steps,
        learning_rate=args.learning_rate,
        batch_size=args.batch_size,
        grad_accum=args.grad_accum,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
