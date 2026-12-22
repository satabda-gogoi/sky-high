"""Temporary Google Colab FastAPI + WebSocket inference server for Sky High v5.

Run on Colab behind a Cloudflare Quick Tunnel (`cloudflared tunnel --url http://127.0.0.1:8000`):
    SKY_HIGH_TOKEN=<secret> uvicorn training.serve_colab:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import threading
import time
from typing import Any
import zipfile

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sky_high.protocol import (
    SYSTEM_INSTRUCTION,
    format_grounding_prompt,
    parse_predicted_coords,
    unpack_ws_frame,
)

app = FastAPI(title="Sky High Colab Grounding Server")

_STATE_LOCK = threading.Lock()
_INFER_LOCK = threading.Lock()
_MODEL: Any = None
_TOKENIZER: Any = None
_ADAPTER_DIR: str = os.environ.get("SKY_HIGH_ADAPTER_DIR", "/content/sky_high_lora_v5")
_AUTH_TOKEN: str = os.environ.get("SKY_HIGH_TOKEN") or secrets.token_urlsafe(24)


def get_auth_token() -> str:
    return _AUTH_TOKEN


def _check_bearer(auth_header: str | None) -> None:
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = auth_header.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(token, _AUTH_TOKEN):
        raise HTTPException(status_code=403, detail="Invalid Bearer token")


def load_model_sync(adapter_dir: Path) -> float:
    """Load Unsloth 4-bit vision adapter and run 1 warmup pass to warm CUDA kernels."""
    global _MODEL, _TOKENIZER, _ADAPTER_DIR
    import torch
    from unsloth import FastVisionModel  # type: ignore[import-not-found]

    if not (adapter_dir / "adapter_config.json").exists():
        # Handle archives zipped with a single nested directory
        nested = list(adapter_dir.glob("*/adapter_config.json"))
        if nested:
            adapter_dir = nested[0].parent
        else:
            raise FileNotFoundError(f"adapter_config.json not found in {adapter_dir}")

    t0 = time.perf_counter()
    model, tokenizer = FastVisionModel.from_pretrained(str(adapter_dir), load_in_4bit=True)
    FastVisionModel.for_inference(model)

    # Warmup pass so the first live request avoids CUDA/JIT compile overhead
    dummy = Image.new("RGB", (64, 64), color=(32, 32, 32))
    run_inference_sync(model, tokenizer, dummy, "Click 'OK'")

    with _STATE_LOCK:
        _MODEL = model
        _TOKENIZER = tokenizer
        _ADAPTER_DIR = str(adapter_dir)
    return round((time.perf_counter() - t0) * 1000.0, 2)


def run_inference_sync(model: Any, tokenizer: Any, pil_img: Image.Image, prompt: str) -> dict[str, Any]:
    """Run deterministic coordinate grounding on an RGB PIL image."""
    import torch

    formatted = format_grounding_prompt(prompt)
    messages = [
        {"role": "system", "content": [{"type": "text", "text": SYSTEM_INSTRUCTION}]},
        {"role": "user", "content": [{"type": "image", "image": pil_img}, {"type": "text", "text": formatted}]},
    ]
    input_text = tokenizer.apply_chat_template(messages, add_generation_prompt=True)
    t0 = time.perf_counter()
    with _INFER_LOCK, torch.inference_mode():
        inputs = tokenizer(pil_img, input_text, add_special_tokens=False, return_tensors="pt").to("cuda")
        output_ids = model.generate(**inputs, max_new_tokens=20, do_sample=False, use_cache=True)
        pred_text = tokenizer.decode(output_ids[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True)
        del inputs, output_ids
    infer_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    coords = parse_predicted_coords(pred_text)
    if coords is None:
        return {"error": f"Unparseable model output: {pred_text!r}", "raw_text": pred_text, "infer_ms": infer_ms}
    return {"x": coords[0], "y": coords[1], "raw_text": pred_text, "infer_ms": infer_ms}


def _ground_webp_sync(webp_bytes: bytes, prompt: str) -> dict[str, Any]:
    with _STATE_LOCK:
        model = _MODEL
        tokenizer = _TOKENIZER
    if model is None or tokenizer is None:
        raise RuntimeError("Model is not loaded yet. Upload adapter first via /upload-adapter/*.")
    with Image.open(io.BytesIO(webp_bytes)) as im:
        rgb = im.convert("RGB")
    return run_inference_sync(model, tokenizer, rgb, prompt)


@app.on_event("startup")
def _auto_load_if_present() -> None:
    adapter_path = Path(_ADAPTER_DIR)
    if (adapter_path / "adapter_config.json").exists() or list(adapter_path.glob("*/adapter_config.json")):
        load_model_sync(adapter_path)


@app.get("/health")
def health() -> dict[str, Any]:
    with _STATE_LOCK:
        loaded = _MODEL is not None
        adapter_dir = _ADAPTER_DIR
    return {"status": "ok", "model_loaded": loaded, "adapter_dir": adapter_dir}


@app.post("/upload-adapter/chunk")
async def upload_adapter_chunk(request: Request, upload_id: str, chunk_index: int) -> dict[str, Any]:
    _check_bearer(request.headers.get("Authorization"))
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", upload_id)
    if not safe_id or chunk_index < 0:
        raise HTTPException(status_code=400, detail="Invalid upload_id or chunk_index")
    body = await request.body()
    part_dir = Path("/tmp") / f"sky_high_upload_{safe_id}"
    part_dir.mkdir(parents=True, exist_ok=True)
    part_path = part_dir / f"part_{chunk_index:05d}"
    part_path.write_bytes(body)
    return {"upload_id": safe_id, "chunk_index": chunk_index, "bytes": len(body)}


@app.post("/upload-adapter/finish")
async def upload_adapter_finish(request: Request) -> dict[str, Any]:
    _check_bearer(request.headers.get("Authorization"))
    payload = await request.json()
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(payload.get("upload_id", "")))
    total_chunks = int(payload.get("total_chunks", 0))
    expected_sha256 = str(payload.get("sha256", "")).strip().lower()
    auto_load = bool(payload.get("auto_load", True))

    part_dir = Path("/tmp") / f"sky_high_upload_{safe_id}"
    zip_path = Path("/tmp") / f"sky_high_adapter_{safe_id}.zip"
    digest = hashlib.sha256()

    with zip_path.open("wb") as out_f:
        for idx in range(total_chunks):
            part_path = part_dir / f"part_{idx:05d}"
            if not part_path.exists():
                raise HTTPException(status_code=400, detail=f"Missing chunk {idx}")
            data = part_path.read_bytes()
            digest.update(data)
            out_f.write(data)

    shutil.rmtree(part_dir, ignore_errors=True)
    actual_sha256 = digest.hexdigest().lower()
    if expected_sha256 and actual_sha256 != expected_sha256:
        zip_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"SHA-256 mismatch: {actual_sha256} != {expected_sha256}")

    dest = Path("/content/sky_high_lora_v5")
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(dest)
    zip_path.unlink(missing_ok=True)

    load_ms = 0.0
    if auto_load:
        load_ms = await run_in_threadpool(load_model_sync, dest)
    return {"status": "ready", "sha256": actual_sha256, "load_ms": load_ms, "adapter_dir": str(dest)}


@app.post("/ground")
async def ground_http(request: Request) -> dict[str, Any]:
    _check_bearer(request.headers.get("Authorization"))
    prompt = request.headers.get("X-Prompt", "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Missing X-Prompt header")
    webp_bytes = await request.body()
    try:
        return await run_in_threadpool(_ground_webp_sync, webp_bytes, prompt)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.websocket("/ws")
async def ground_ws(websocket: WebSocket) -> None:
    auth = websocket.headers.get("Authorization") or f"Bearer {websocket.query_params.get('token', '')}"
    try:
        _check_bearer(auth)
    except HTTPException:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    try:
        while True:
            payload = await websocket.receive_bytes()
            try:
                prompt, webp_bytes = unpack_ws_frame(payload)
                result = await run_in_threadpool(_ground_webp_sync, webp_bytes, prompt)
            except Exception as exc:
                result = {"error": str(exc)}
            await websocket.send_text(json.dumps(result))
    except WebSocketDisconnect:
        return
