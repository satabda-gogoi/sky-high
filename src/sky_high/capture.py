"""DPI-aware Windows screen and foreground window capture utilities."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import sys
from dataclasses import dataclass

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
