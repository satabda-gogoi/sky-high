"""DPI-aware Windows screen and foreground window capture utilities."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import io
import os
import sys
from dataclasses import dataclass
from typing import Any

import mss
from PIL import Image

from sky_high.dataset.schema import BoundingBox

_DPI_INITIALIZED = False


@dataclass(frozen=True)
class ForegroundWindowInfo:
    """Metadata and screen-space bounds for the active Windows window."""

    hwnd: int
    title: str
    app_name: str
    bbox: BoundingBox
    dpi_scale: float


@dataclass(frozen=True)
class ScreenCapture:
    """Captured screenshot image paired with virtual-screen origin metadata."""

    image: Image.Image
    origin_x: int
    origin_y: int
    width: int
    height: int


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor V2 DPI awareness on Windows so pixel coords match physical DWM."""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED or sys.platform != "win32":
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        elif hasattr(ctypes.windll, "shcore"):
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except OSError:
        pass
    _DPI_INITIALIZED = True


def _get_process_name(pid: int) -> str:
    """Resolve executable basename for a Windows PID without external dependencies."""
    if sys.platform != "win32" or pid <= 0:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf_size = ctypes.wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_size)):
            return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(handle)
    return ""


def get_window_dpi_scale(hwnd: int) -> float:
    """Return DPI scale factor (e.g., 1.0, 1.25, 1.5) for a given HWND."""
    if sys.platform != "win32" or not hwnd:
        return 1.0
    user32 = ctypes.windll.user32
    if hasattr(user32, "GetDpiForWindow"):
        dpi = user32.GetDpiForWindow(hwnd)
        if dpi > 0:
            return round(dpi / 96.0, 4)
    return 1.0


def get_foreground_window_info() -> ForegroundWindowInfo | None:
    """Return title, process name, physical rect, and DPI scale of the foreground window."""
    if sys.platform != "win32":
        return None
    enable_dpi_awareness()
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None

    length = user32.GetWindowTextLengthW(hwnd)
    title_buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title_buf, length + 1)

    rect = ctypes.wintypes.RECT()
    # Prefer DWMWA_EXTENDED_FRAME_BOUNDS (9) to exclude invisible drop-shadow margins
    dwmapi = getattr(ctypes.windll, "dwmapi", None)
    got_dwm = False
    if dwmapi is not None:
        hr = dwmapi.DwmGetWindowAttribute(
            ctypes.wintypes.HWND(hwnd),
            9,
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        got_dwm = hr == 0
    if not got_dwm and not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None

    pid = ctypes.wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

    bbox = BoundingBox(
        left=rect.left,
        top=rect.top,
        right=max(rect.left + 1, rect.right),
        bottom=max(rect.top + 1, rect.bottom),
    )
    return ForegroundWindowInfo(
        hwnd=int(hwnd),
        title=title_buf.value,
        app_name=_get_process_name(pid.value),
        bbox=bbox,
        dpi_scale=get_window_dpi_scale(hwnd),
    )


def capture_screen(monitor_index: int = 1, region: BoundingBox | None = None) -> ScreenCapture:
    """Capture a monitor or specific screen-space BoundingBox as an RGB PIL Image."""
    enable_dpi_awareness()
    with mss.mss() as sct:
        if region is not None:
            grab_box = {
                "left": region.left,
                "top": region.top,
                "width": max(1, region.width),
                "height": max(1, region.height),
            }
        else:
            mon = sct.monitors[monitor_index]
            grab_box = {
                "left": mon["left"],
                "top": mon["top"],
                "width": mon["width"],
                "height": mon["height"],
            }
        raw = sct.grab(grab_box)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        return ScreenCapture(
            image=img,
            origin_x=grab_box["left"],
            origin_y=grab_box["top"],
            width=img.width,
            height=img.height,
        )


def crop_to_bbox(
    image: Image.Image,
    crop_bbox: BoundingBox,
    image_origin_x: int = 0,
    image_origin_y: int = 0,
) -> tuple[Image.Image, BoundingBox]:
    """Crop an image to a screen-space BoundingBox and return (cropped_img, clamped_local_box)."""
    local_box = crop_bbox.translate(-image_origin_x, -image_origin_y).clamp(
        image.width, image.height
    )
    if local_box.width <= 0 or local_box.height <= 0:
        raise ValueError(f"Crop region {crop_bbox} falls outside image {image.size}")
    cropped = image.crop((local_box.left, local_box.top, local_box.right, local_box.bottom))
    return cropped, local_box.translate(image_origin_x, image_origin_y)


def remap_bbox_to_crop(target_bbox: BoundingBox, crop_screen_bbox: BoundingBox) -> BoundingBox | None:
    """Convert an absolute screen-space target box into crop-local coordinates, or None if outside."""
    shifted = target_bbox.translate(-crop_screen_bbox.left, -crop_screen_bbox.top)
    clamped = shifted.clamp(crop_screen_bbox.width, crop_screen_bbox.height)
    if clamped.width <= 0 or clamped.height <= 0:
        return None
    return clamped


@dataclass(frozen=True)
class EncodedFrame:
    """Compressed WebP frame bytes paired with physical screen-space region metadata."""

    webp_bytes: bytes
    origin_x: int
    origin_y: int
    region_width: int
    region_height: int
    encoded_width: int
    encoded_height: int
    backend: str


def _resize_dims(width: int, height: int, max_edge: int) -> tuple[int, int]:
    longest = max(width, height)
    if longest <= max_edge or max_edge <= 0:
        return width, height
    scale = max_edge / longest
    return max(1, round(width * scale)), max(1, round(height * scale))


def encode_bgra_or_bgr_webp(
    frame_bgr: Any,
    origin_x: int,
    origin_y: int,
    max_edge: int = 960,
    quality: int = 75,
    image_format: str = "webp",
) -> EncodedFrame:
    """Resize a BGR/BGRA NumPy array and encode directly to WebP or JPEG bytes via OpenCV (or PIL fallback)."""
    height, width = int(frame_bgr.shape[0]), int(frame_bgr.shape[1])
    target_w, target_h = _resize_dims(width, height, max_edge)
    fmt = image_format.strip().lower()
    is_jpeg = fmt in {"jpg", "jpeg"}

    try:
        import cv2  # type: ignore[import-not-found]

        img = frame_bgr[:, :, :3] if frame_bgr.shape[2] == 4 else frame_bgr
        if (target_w, target_h) != (width, height):
            img = cv2.resize(img, (target_w, target_h), interpolation=cv2.INTER_AREA)
        if is_jpeg:
            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        else:
            ok, buf = cv2.imencode(".webp", img, [int(cv2.IMWRITE_WEBP_QUALITY), quality])
        if ok:
            return EncodedFrame(
                webp_bytes=buf.tobytes(),
                origin_x=origin_x,
                origin_y=origin_y,
                region_width=width,
                region_height=height,
                encoded_width=target_w,
                encoded_height=target_h,
                backend=f"cv2:{'jpg' if is_jpeg else 'webp'}",
            )
    except ImportError:
        pass

    # Pillow fallback if OpenCV is unavailable
    mode = "BGRX" if frame_bgr.shape[2] == 4 else "BGR"
    pil_img = Image.frombytes("RGB", (width, height), frame_bgr.tobytes(), "raw", mode)
    if (target_w, target_h) != (width, height):
        pil_img = pil_img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    pil_img.save(out, format="JPEG" if is_jpeg else "WEBP", quality=quality)
    return EncodedFrame(
        webp_bytes=out.getvalue(),
        origin_x=origin_x,
        origin_y=origin_y,
        region_width=width,
        region_height=height,
        encoded_width=target_w,
        encoded_height=target_h,
        backend=f"pillow:{'jpg' if is_jpeg else 'webp'}",
    )


class FastScreenCapturer:
    """Low-latency Windows screen capturer using DXcam (GPU Desktop Duplication) with persistent MSS fallback."""

    def __init__(self, prefer_dxcam: bool = True, monitor_index: int = 1, async_dxcam: bool = True) -> None:
        enable_dpi_awareness()
        self.monitor_index = monitor_index
        self.backend_name = "mss"
        self._dxcam_cam: Any = None
        self._dxcam_async = False
        self._last_dxcam_frame: Any = None
        self._sct: Any = None

        if prefer_dxcam and sys.platform == "win32":
            try:
                import dxcam  # type: ignore[import-not-found]

                # dxcam output_idx is 0-based for primary monitor
                cam = dxcam.create(output_idx=max(0, monitor_index - 1), output_color="BGR")
                if cam is not None:
                    self._dxcam_cam = cam
                    self.backend_name = "dxcam"
                    if async_dxcam:
                        try:
                            cam.start(target_fps=30, video_mode=True)
                            self._dxcam_async = True
                        except Exception:
                            self._dxcam_async = False
            except Exception:
                self._dxcam_cam = None

        if self._dxcam_cam is None:
            self._sct = mss.mss()

    def __enter__(self) -> FastScreenCapturer:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Release underlying capture handles cleanly."""
        if self._dxcam_cam is not None:
            try:
                if self._dxcam_async:
                    try:
                        self._dxcam_cam.stop()
                    except Exception:
                        pass
                del self._dxcam_cam
            finally:
                self._dxcam_cam = None
                self._dxcam_async = False
        if self._sct is not None:
            try:
                self._sct.close()
            finally:
                self._sct = None

    def _ensure_mss(self) -> Any:
        if self._sct is None:
            self._sct = mss.mss()
        return self._sct

    def grab_encoded(
        self,
        region: BoundingBox | None = None,
        max_edge: int = 960,
        quality: int = 75,
        image_format: str = "webp",
    ) -> EncodedFrame:
        """Capture full monitor or screen-space region and encode directly to compressed WebP/JPEG."""
        if self._dxcam_cam is not None:
            try:
                import numpy as np  # type: ignore[import-not-found]

                if self._dxcam_async:
                    frame = self._dxcam_cam.get_latest_frame()
                else:
                    frame = self._dxcam_cam.grab()
                    if frame is None:
                        frame = self._last_dxcam_frame
                    if frame is None:
                        frame = self._dxcam_cam.grab()
                if frame is not None:
                    self._last_dxcam_frame = frame
                    h, w = int(frame.shape[0]), int(frame.shape[1])
                    if region is not None:
                        x1 = max(0, min(w - 1, region.left))
                        y1 = max(0, min(h - 1, region.top))
                        x2 = max(x1 + 1, min(w, region.right))
                        y2 = max(y1 + 1, min(h, region.bottom))
                        cropped = np.ascontiguousarray(frame[y1:y2, x1:x2])
                        encoded = encode_bgra_or_bgr_webp(
                            cropped, x1, y1, max_edge=max_edge, quality=quality, image_format=image_format
                        )
                    else:
                        encoded = encode_bgra_or_bgr_webp(
                            frame, 0, 0, max_edge=max_edge, quality=quality, image_format=image_format
                        )
                    return EncodedFrame(
                        webp_bytes=encoded.webp_bytes,
                        origin_x=encoded.origin_x,
                        origin_y=encoded.origin_y,
                        region_width=encoded.region_width,
                        region_height=encoded.region_height,
                        encoded_width=encoded.encoded_width,
                        encoded_height=encoded.encoded_height,
                        backend=f"dxcam+{encoded.backend}",
                    )
            except Exception:
                # Fall back seamlessly to persistent MSS if DXGI resets or fails
                if self._dxcam_async and self._dxcam_cam is not None:
                    try:
                        self._dxcam_cam.stop()
                    except Exception:
                        pass
                self._dxcam_cam = None
                self._dxcam_async = False
                self.backend_name = "mss"

        import numpy as np  # type: ignore[import-not-found]

        sct = self._ensure_mss()
        if region is not None:
            grab_box = {
                "left": region.left,
                "top": region.top,
                "width": max(1, region.width),
                "height": max(1, region.height),
            }
        else:
            mon = sct.monitors[self.monitor_index]
            grab_box = {
                "left": mon["left"],
                "top": mon["top"],
                "width": mon["width"],
                "height": mon["height"],
            }
        raw = sct.grab(grab_box)
        arr = np.asarray(raw)
        encoded = encode_bgra_or_bgr_webp(
            arr,
            grab_box["left"],
            grab_box["top"],
            max_edge=max_edge,
            quality=quality,
            image_format=image_format,
        )
        return EncodedFrame(
            webp_bytes=encoded.webp_bytes,
            origin_x=encoded.origin_x,
            origin_y=encoded.origin_y,
            region_width=encoded.region_width,
            region_height=encoded.region_height,
            encoded_width=encoded.encoded_width,
            encoded_height=encoded.encoded_height,
            backend=f"mss+{encoded.backend}",
        )
