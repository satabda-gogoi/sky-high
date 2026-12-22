"""Low-latency Windows live grounding client talking to Colab via Cloudflare Tunnel."""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import hashlib
import io
import json
import math
from pathlib import Path
import statistics
import sys
import time
from typing import Any, Iterable
import uuid

from PIL import Image, ImageDraw

from sky_high.capture import (
    EncodedFrame,
    FastScreenCapturer,
    enable_dpi_awareness,
    get_foreground_window_info,
)
from sky_high.protocol import pack_ws_frame

_VK_ESCAPE = 0x1B
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_INPUT_MOUSE = 0


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT)]

    _anonymous_ = ("_u",)
    _fields_ = [("type", ctypes.wintypes.DWORD), ("_u", _U)]


def map_norm_to_screen(
    norm_x: int,
    norm_y: int,
    origin_x: int,
    origin_y: int,
    region_width: int,
    region_height: int,
) -> tuple[int, int]:
    """Map [0..1000] normalized coordinates back to physical screen coordinates."""
    nx = max(0, min(1000, int(norm_x)))
    ny = max(0, min(1000, int(norm_y)))
    sx = origin_x + round(nx * max(1, region_width) / 1000.0)
    sy = origin_y + round(ny * max(1, region_height) / 1000.0)
    return int(sx), int(sy)


def save_crosshair_preview(
    webp_bytes: bytes,
    norm_x: int,
    norm_y: int,
    out_path: Path,
    label: str = "",
) -> Path:
    """Render predicted coordinates onto the sent WebP frame for safe visual verification."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(webp_bytes)) as im:
        rgb = im.convert("RGB")
    px = round(max(0, min(1000, norm_x)) * rgb.width / 1000.0)
    py = round(max(0, min(1000, norm_y)) * rgb.height / 1000.0)
    draw = ImageDraw.Draw(rgb)
    r = 12
    draw.ellipse((px - r, py - r, px + r, py + r), outline=(0, 255, 100), width=3)
    draw.line((px - 20, py, px + 20, py), fill=(255, 60, 60), width=2)
    draw.line((px, py - 20, px, py + 20), fill=(255, 60, 60), width=2)
    if label:
        draw.rectangle((8, 8, min(rgb.width - 8, 16 + len(label) * 7), 30), fill=(0, 0, 0))
        draw.text((12, 12), label, fill=(255, 255, 255))
    rgb.save(out_path, format="PNG")
    return out_path


def is_escape_pressed() -> bool:
    """Return True if the physical Esc key is currently pressed (kill switch)."""
    if sys.platform != "win32":
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(_VK_ESCAPE) & 0x8000)


def send_win32_click(screen_x: int, screen_y: int) -> None:
    """Move cursor to physical (screen_x, screen_y) and perform a left click via Win32 SendInput."""
    if sys.platform != "win32":
        raise RuntimeError("Win32 SendInput is only supported on Windows")
    enable_dpi_awareness()
    user32 = ctypes.windll.user32
    vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
    vw = max(1, user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    vh = max(1, user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN

    abs_x = int(round((screen_x - vx) * 65535.0 / max(1, vw - 1)))
    abs_y = int(round((screen_y - vy) * 65535.0 / max(1, vh - 1)))
    abs_x = max(0, min(65535, abs_x))
    abs_y = max(0, min(65535, abs_y))

    extra = ctypes.c_ulong(0)
    move_flags = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
    events = (
        _INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(dx=abs_x, dy=abs_y, mouseData=0, dwFlags=move_flags, time=0, dwExtraInfo=ctypes.pointer(extra))),
        _INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=_MOUSEEVENTF_LEFTDOWN, time=0, dwExtraInfo=ctypes.pointer(extra))),
        _INPUT(type=_INPUT_MOUSE, mi=_MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=_MOUSEEVENTF_LEFTUP, time=0, dwExtraInfo=ctypes.pointer(extra))),
    )
    arr = (_INPUT * 3)(*events)
    user32.SendInput(3, arr, ctypes.sizeof(_INPUT))


def upload_adapter_chunked(
    base_url: str,
    token: str,
    zip_path: Path,
    chunk_size_mb: int = 16,
) -> dict[str, Any]:
    """Stream a LoRA adapter zip in <=16 MB chunks over keep-alive HTTPS (avoids Cloudflare 100 MB limit)."""
    import httpx  # type: ignore[import-not-found]

    if not zip_path.exists():
        raise FileNotFoundError(f"Adapter archive not found: {zip_path}")

    base = base_url.rstrip("/")
    chunk_bytes = max(1, chunk_size_mb) * 1024 * 1024
    total_size = zip_path.stat().st_size
    total_chunks = max(1, math.ceil(total_size / chunk_bytes))
    upload_id = uuid.uuid4().hex[:12]
    headers = {"Authorization": f"Bearer {token}"}
    digest = hashlib.sha256()

    t0 = time.perf_counter()
    with httpx.Client(timeout=120.0) as client:
        with zip_path.open("rb") as fh:
            for idx in range(total_chunks):
                chunk = fh.read(chunk_bytes)
                digest.update(chunk)
                resp = client.post(
                    f"{base}/upload-adapter/chunk",
                    params={"upload_id": upload_id, "chunk_index": idx},
                    content=chunk,
                    headers=headers,
                )
                resp.raise_for_status()
                elapsed = max(0.01, time.perf_counter() - t0)
                sent_mb = ((idx * chunk_bytes) + len(chunk)) / (1024 * 1024)
                total_mb = total_size / (1024 * 1024)
                print(
                    f"Uploaded chunk {idx + 1}/{total_chunks} ({sent_mb:.1f}/{total_mb:.1f} MB, {sent_mb / elapsed:.1f} MB/s)",
                    flush=True,
                )

        print("Finalizing & warming up v5 model on Colab GPU...")
        fin = client.post(
            f"{base}/upload-adapter/finish",
            json={
                "upload_id": upload_id,
                "total_chunks": total_chunks,
                "sha256": digest.hexdigest(),
                "auto_load": True,
            },
            headers=headers,
        )
        fin.raise_for_status()
        return dict(fin.json())


class LiveGrounderClient:
    """Persistent WebSocket client with HTTP keep-alive fallback for low-latency Colab inference."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._ws: Any = None
        self._http: Any = None

    def __enter__(self) -> LiveGrounderClient:
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def connect(self) -> None:
        ws_url = self.base_url.replace("https://", "wss://").replace("http://", "ws://") + "/ws"
        try:
            from websockets.sync.client import connect as ws_connect  # type: ignore[import-not-found]

            self._ws = ws_connect(
                ws_url,
                additional_headers={"Authorization": f"Bearer {self.token}"},
                open_timeout=15.0,
                max_size=16 * 1024 * 1024,
            )
        except Exception:
            self._ws = None
        import httpx  # type: ignore[import-not-found]

        self._http = httpx.Client(timeout=30.0)

    def close(self) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            finally:
                self._ws = None
        if self._http is not None:
            try:
                self._http.close()
            finally:
                self._http = None

    def ground(self, prompt: str, webp_bytes: bytes) -> dict[str, Any]:
        if self._ws is not None:
            try:
                self._ws.send(pack_ws_frame(prompt, webp_bytes))
                raw = self._ws.recv()
                return dict(json.loads(raw))
            except Exception:
                self._ws = None

        assert self._http is not None
        resp = self._http.post(
            f"{self.base_url}/ground",
            content=webp_bytes,
            headers={
                "Authorization": f"Bearer {self.token}",
                "X-Prompt": prompt,
                "Content-Type": "application/octet-stream",
            },
        )
        resp.raise_for_status()
        return dict(resp.json())


def _capture_once(
    capturer: FastScreenCapturer,
    scope: str,
    max_edge: int,
    quality: int,
    image_format: str,
) -> tuple[EncodedFrame, float, str]:
    t0 = time.perf_counter()
    region = None
    app_label = "screen"
    if scope == "foreground":
        win = get_foreground_window_info()
        if win is not None:
            region = win.bbox
            app_label = win.app_name or "foreground"
    frame = capturer.grab_encoded(region=region, max_edge=max_edge, quality=quality, image_format=image_format)
    cap_enc_ms = (time.perf_counter() - t0) * 1000.0
    return frame, cap_enc_ms, app_label


def run_benchmark(
    capturer: FastScreenCapturer,
    client: LiveGrounderClient,
    prompt: str,
    scope: str,
    runs: int,
    max_edge: int,
    quality: int,
    image_format: str,
) -> None:
    """Measure end-to-end local capture/encode + Colab network/inference latency."""
    cap_times: list[float] = []
    rtt_times: list[float] = []
    infer_times: list[float] = []
    total_times: list[float] = []
    sizes_kb: list[float] = []

    for i in range(runs):
        t_start = time.perf_counter()
        frame, cap_ms, _ = _capture_once(capturer, scope, max_edge, quality, image_format)
        t_net = time.perf_counter()
        res = client.ground(prompt, frame.webp_bytes)
        rtt_ms = (time.perf_counter() - t_net) * 1000.0
        total_ms = (time.perf_counter() - t_start) * 1000.0
        cap_times.append(cap_ms)
        rtt_times.append(rtt_ms)
        infer_times.append(float(res.get("infer_ms", 0.0)))
        total_times.append(total_ms)
        sizes_kb.append(len(frame.webp_bytes) / 1024.0)
        print(
            f"[{i + 1}/{runs}] backend={frame.backend} payload={sizes_kb[-1]:.1f}KB "
            f"cap+enc={cap_ms:.1f}ms rtt+infer={rtt_ms:.1f}ms (gpu={infer_times[-1]:.1f}ms) "
            f"total={total_ms:.1f}ms -> {res.get('x')},{res.get('y')}"
        )

    print(
        "Summary median:",
        f"cap+enc={statistics.median(cap_times):.1f}ms,",
        f"rtt+infer={statistics.median(rtt_times):.1f}ms,",
        f"gpu={statistics.median(infer_times):.1f}ms,",
        f"total={statistics.median(total_times):.1f}ms,",
        f"avg_kb={statistics.mean(sizes_kb):.1f}KB",
    )


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Low-latency Windows live client for Colab Sky High server.")
    parser.add_argument("--url", required=True, help="Cloudflare Tunnel URL (https://*.trycloudflare.com)")
    parser.add_argument("--token", required=True, help="Bearer token printed by Colab server")
    parser.add_argument("--upload-adapter", type=Path, default=None, help="Upload adapter zip in 16 MB chunks and warm up.")
    parser.add_argument("--prompt", default="", help="Grounding action prompt (if omitted, runs interactive loop).")
    parser.add_argument("--scope", choices=("foreground", "screen"), default="foreground")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds to wait before capturing (useful to switch windows).")
    parser.add_argument("--max-edge", type=int, default=960)
    parser.add_argument("--quality", type=int, default=75)
    parser.add_argument("--format", choices=("jpeg", "webp"), default="jpeg", help="Transfer image codec (jpeg is faster to encode).")
    parser.add_argument("--execute", action="store_true", help="Actually click via Win32 SendInput (default is safe dry-run).")
    parser.add_argument("--benchmark", type=int, default=0, help="Run N live latency measurements without clicking.")
    parser.add_argument("--preview-dir", type=Path, default=Path("data/live_test"))
    parser.add_argument("--no-dxcam", action="store_true", help="Force persistent MSS capture instead of DXcam.")
    parser.add_argument("--no-dxcam-async", action="store_true", help="Use synchronous DXcam grab() instead of ring buffer.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.upload_adapter is not None:
        res = upload_adapter_chunked(args.url, args.token, args.upload_adapter)
        print("Upload & warmup result:", res)
        if not args.prompt and args.benchmark <= 0:
            return 0

    with (
        FastScreenCapturer(prefer_dxcam=not args.no_dxcam, async_dxcam=not args.no_dxcam_async) as capturer,
        LiveGrounderClient(args.url, args.token) as client,
    ):
        print(f"Capture backend: {capturer.backend_name} | Transport: {'WebSocket' if client._ws else 'HTTP'}")

        if args.benchmark > 0:
            bench_prompt = args.prompt or "Click the 'File' menu item"
            if args.delay > 0:
                time.sleep(args.delay)
            run_benchmark(capturer, client, bench_prompt, args.scope, args.benchmark, args.max_edge, args.quality, args.format)
            return 0

        def _handle_one(prompt_text: str, idx: int) -> None:
            if args.delay > 0:
                print(f"Capturing in {args.delay:.1f}s...")
                time.sleep(args.delay)
            if is_escape_pressed():
                print("Aborted: Esc key pressed.")
                return
            t0 = time.perf_counter()
            frame, cap_ms, app_label = _capture_once(capturer, args.scope, args.max_edge, args.quality, args.format)
            t_net = time.perf_counter()
            res = client.ground(prompt_text, frame.webp_bytes)
            rtt_ms = (time.perf_counter() - t_net) * 1000.0
            total_ms = (time.perf_counter() - t0) * 1000.0
            if "x" not in res or "y" not in res:
                print("Inference error:", res)
                return
            sx, sy = map_norm_to_screen(
                res["x"], res["y"], frame.origin_x, frame.origin_y, frame.region_width, frame.region_height
            )
            preview = save_crosshair_preview(
                frame.webp_bytes,
                res["x"],
                res["y"],
                args.preview_dir / f"live_{idx:03d}_{app_label}.png",
                label=f"{res['x']},{res['y']} ({total_ms:.0f}ms)",
            )
            print(
                f"[{app_label}] norm=({res['x']},{res['y']}) screen=({sx},{sy}) "
                f"cap+enc={cap_ms:.1f}ms rtt+infer={rtt_ms:.1f}ms gpu={res.get('infer_ms')}ms "
                f"total={total_ms:.1f}ms payload={len(frame.webp_bytes)/1024:.1f}KB preview={preview}"
            )
            if args.execute:
                if is_escape_pressed():
                    print("Click aborted: Esc pressed.")
                    return
                send_win32_click(sx, sy)
                print(f"Clicked screen ({sx}, {sy})")

        if args.prompt:
            _handle_one(args.prompt, 1)
            return 0

        idx = 1
        print("Interactive mode: enter prompt (e.g. Click 'File'), or 'quit' to exit.")
        while True:
            try:
                line = input("sky-high> ").strip()
            except EOFError:
                break
            if not line or line.lower() in {"q", "quit", "exit"}:
                break
            _handle_one(line, idx)
            idx += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
