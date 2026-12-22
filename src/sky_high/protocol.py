"""Shared binary WebSocket framing and grounding prompt/coordinate protocol."""

from __future__ import annotations

import json
import re
import struct

SYSTEM_INSTRUCTION = (
    "You are a fast Windows GUI coordinate grounder. "
    "Return only normalized [0-1000] JSON coordinates for the requested UI element."
)
_COORD_RE = re.compile(r'"x"\s*:\s*(\d+)\s*,\s*"y"\s*:\s*(\d+)')


def format_grounding_prompt(prompt: str) -> str:
    """Match Sky High training prompt formatting if caller passes a plain action description."""
    text = prompt.strip()
    if not text.startswith("Target:"):
        text = f"Target: {text}"
    if "JSON coordinates" not in text:
        text = f"{text.rstrip('.')}. Return only normalized [0-1000] JSON coordinates."
    return text


def parse_predicted_coords(text: str) -> tuple[int, int] | None:
    """Extract normalized [0..1000] (x, y) coordinates from model output."""
    try:
        parsed = json.loads(text.strip())
        if "x" in parsed and "y" in parsed:
            return max(0, min(1000, int(parsed["x"]))), max(0, min(1000, int(parsed["y"])))
    except Exception:
        pass
    match = _COORD_RE.search(text)
    if match:
        return max(0, min(1000, int(match.group(1)))), max(0, min(1000, int(match.group(2))))
    return None


def pack_ws_frame(prompt: str, webp_bytes: bytes) -> bytes:
    """Pack a binary WebSocket grounding request: uint32 header_len + JSON + WebP bytes."""
    header = json.dumps({"prompt": prompt}, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(header)) + header + webp_bytes


def unpack_ws_frame(payload: bytes) -> tuple[str, bytes]:
    """Decode binary WebSocket frame: uint32 header_len + JSON header + raw WebP bytes."""
    if len(payload) < 4:
        raise ValueError("WebSocket frame too short")
    (header_len,) = struct.unpack(">I", payload[:4])
    if len(payload) < 4 + header_len:
        raise ValueError("Truncated WebSocket frame header")
    header = json.loads(payload[4 : 4 + header_len].decode("utf-8"))
    prompt = str(header["prompt"])
    webp_bytes = payload[4 + header_len :]
    return prompt, webp_bytes
