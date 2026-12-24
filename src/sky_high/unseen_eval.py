"""Live unseen-app evaluation and visual debugging runner for Sky High via Colab tunnel."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import html
import io
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Iterable, Literal

from PIL import Image, ImageDraw, ImageStat

from sky_high.capture import FastScreenCapturer, capture_screen, enable_dpi_awareness, get_foreground_window_info
from sky_high.dataset.collect_batch1 import (
    _VK_ESCAPE,
    _VK_RETURN,
    _close_hwnd,
    _list_windows_by_class,
    _prepare_window,
    _press_key,
    _type_text,
    _wait_for_new_window,
)
from sky_high.dataset.collect_batch3_v6 import (
    _CREATE_NO_WINDOW,
    _discover_browsers,
    _list_visible_windows,
    _safe_terminate,
    _wait_for_new_matching_window,
    _wait_for_uia_ready,
)
from sky_high.dataset.schema import BoundingBox
from sky_high.dataset.uia_harvester import minimize_all_windows, restore_all_windows
from sky_high.dataset.v6_sandbox_pages import ensure_v6_sandbox
from sky_high.live_client import (
    LiveGrounderClient,
    is_escape_pressed,
    map_norm_to_screen,
    send_win32_click,
)

_UNSEEN_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHigh Unseen Checkout Studio</title>
<style>
  body { margin: 0; font-family: Segoe UI, sans-serif; background: #fff7ed; color: #27272a; padding: 24px; }
  .shell { max-width: 820px; margin: 0 auto; background: #ffffff; border: 2px solid #fdba74; border-radius: 14px; padding: 22px 26px; }
  .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; }
  .tabs { display: flex; gap: 10px; margin-bottom: 18px; }
  [role="tab"] { padding: 9px 16px; border-radius: 8px; border: 1px solid #fed7aa; background: #ffedd5; font-weight: 600; cursor: pointer; }
  [role="tab"][aria-selected="true"] { background: #ea580c; border-color: #ea580c; color: #fff; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 16px; }
  label.field { display: flex; flex-direction: column; gap: 6px; font-weight: 600; }
  input[type="text"], select { padding: 9px 12px; border: 1px solid #d4d4d8; border-radius: 8px; font-size: 14px; }
  .options { display: flex; gap: 20px; margin-bottom: 18px; flex-wrap: wrap; }
  .actions { display: flex; gap: 12px; }
  button { padding: 10px 18px; border-radius: 8px; border: 1px solid #a1a1aa; background: #f4f4f5; font-weight: 600; cursor: pointer; }
  button.primary { background: #059669; border-color: #059669; color: #fff; }
  button.ghost { background: #fff; border-color: #e11d48; color: #e11d48; }
</style>
</head>
<body>
  <div class="shell">
    <div class="header">
      <h2 style="margin:0;">SkyHigh Unseen Checkout Studio</h2>
      <button type="button" class="ghost" id="btn-clear">Clear Cart</button>
    </div>
    <div class="tabs" role="tablist">
      <button type="button" role="tab" aria-selected="true" id="tab-monthly">Monthly Plan</button>
      <button type="button" role="tab" aria-selected="false" id="tab-annual">Annual Plan</button>
    </div>
    <div class="grid">
      <label class="field">Promo Code
        <input type="text" id="promo" aria-label="Promo Code" placeholder="SAVE20" />
      </label>
      <label class="field">Payment Currency
        <select id="currency" aria-label="Payment Currency">
          <option>USD ($)</option>
          <option>INR (Rs)</option>
          <option>EUR (€)</option>
        </select>
      </label>
    </div>
    <div class="options">
      <label><input type="checkbox" id="priority" /> Enable Priority Support</label>
      <label><input type="radio" name="ship" checked /> Standard Delivery</label>
      <label><input type="radio" name="ship" /> Express Courier</label>
    </div>
    <div class="actions">
      <button type="button" id="btn-apply">Apply Coupon</button>
      <button type="button" class="primary" id="btn-confirm">Confirm Order</button>
    </div>
    <p id="checkout-status">Waiting for confirmation</p>
  </div>
<script>
document.querySelectorAll('[role="tab"]').forEach((t) => {
  t.addEventListener('click', () => {
    document.querySelectorAll('[role="tab"]').forEach((x) => x.setAttribute('aria-selected', 'false'));
    t.setAttribute('aria-selected', 'true');
    document.getElementById('checkout-status').textContent = 'Switched to ' + t.textContent;
  });
});
document.querySelectorAll('button').forEach((b) => {
  b.addEventListener('click', () => {
    document.getElementById('checkout-status').textContent = 'Clicked ' + b.textContent;
  });
});
</script>
</body>
</html>
"""


@dataclass(frozen=True)
class StepSpec:
    """One visible-on-screen grounding step inside an unseen workflow."""

    prompt: str
    scope: Literal["foreground", "screen"] = "foreground"
    wait_before_sec: float = 0.6
    post_click_wait_sec: float = 0.35
    type_after: str = ""
    press_enter_after: bool = False
    expected_keywords: tuple[str, ...] = ()


@dataclass
class ScenarioSpec:
    """Multi-step unseen app test scenario (setup -> visible steps -> teardown)."""

    name: str
    title: str
    description: str
    steps: list[StepSpec]
    setup: Callable[[], dict[str, Any]]
    teardown: Callable[[dict[str, Any]], None]


@dataclass
class StepResult:
    """Recorded grounding prediction, timing, UIA hit inspection, and preview path."""

    scenario: str
    step_index: int
    prompt: str
    scope: str
    app_label: str
    norm_x: int
    norm_y: int
    screen_x: int
    screen_y: int
    cap_enc_ms: float
    rtt_infer_ms: float
    gpu_infer_ms: float
    total_ms: float
    payload_kb: float
    executed: bool
    aborted: bool
    image_rel: str
    uia_hit_name: str = ""
    uia_hit_type: str = ""
    keyword_match: bool | None = None
    error: str = ""


def ensure_unseen_web_page(out_dir: Path = Path("data/unseen_eval/web")) -> Path:
    """Write a never-seen local HTML5 checkout/tab UI for unseen browser grounding."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "06_unseen_checkout_studio.html"
    target.write_text(_UNSEEN_HTML, encoding="utf-8")
    return target.resolve()


def inspect_point_uia(screen_x: int, screen_y: int) -> dict[str, Any] | None:
    """Inspect whichever live Windows UIA control sits at physical (screen_x, screen_y)."""
    if sys.platform != "win32":
        return None
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            ctrl = auto.ControlFromPoint(int(screen_x), int(screen_y))
            name = " ".join((getattr(ctrl, "Name", "") or "").split())
            auto_id = " ".join((getattr(ctrl, "AutomationId", "") or "").split())
            ctrl_type = getattr(ctrl, "ControlTypeName", "") or ""
            rect = getattr(ctrl, "BoundingRectangle", None)
            bbox = None
            if rect is not None and rect.right > rect.left and rect.bottom > rect.top:
                bbox = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
            return {
                "name": name or auto_id,
                "control_type": ctrl_type,
                "bbox": bbox,
            }
    except Exception:
        return None


_OVERLAY_WNDPROC: Any = None
_OVERLAY_CLASS_REGISTERED = False


def show_target_overlay(screen_x: int, screen_y: int, prompt: str = "", duration_ms: int = 650) -> None:
    """Display a brief translucent non-activating target crosshair directly on Windows screen."""
    global _OVERLAY_WNDPROC, _OVERLAY_CLASS_REGISTERED
    if sys.platform != "win32" or duration_ms <= 0:
        return
    try:
        import ctypes
        import ctypes.wintypes

        enable_dpi_awareness()
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        kernel32 = ctypes.windll.kernel32

        user32.DefWindowProcW.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.wintypes.UINT,
            ctypes.wintypes.WPARAM,
            ctypes.wintypes.LPARAM,
        ]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        user32.CreateWindowExW.restype = ctypes.wintypes.HWND
        user32.GetDC.argtypes = [ctypes.wintypes.HWND]
        user32.GetDC.restype = ctypes.wintypes.HDC
        user32.ReleaseDC.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HDC]
        user32.DestroyWindow.argtypes = [ctypes.wintypes.HWND]
        user32.SetLayeredWindowAttributes.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.wintypes.COLORREF,
            ctypes.wintypes.BYTE,
            ctypes.wintypes.DWORD,
        ]
        user32.ShowWindow.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
        user32.UpdateWindow.argtypes = [ctypes.wintypes.HWND]
        user32.DrawTextW.argtypes = [
            ctypes.wintypes.HDC,
            ctypes.wintypes.LPCWSTR,
            ctypes.c_int,
            ctypes.POINTER(ctypes.wintypes.RECT),
            ctypes.wintypes.UINT,
        ]
        gdi32.CreateSolidBrush.restype = ctypes.wintypes.HBRUSH
        gdi32.CreatePen.restype = ctypes.wintypes.HGDIOBJ
        gdi32.GetStockObject.restype = ctypes.wintypes.HGDIOBJ
        gdi32.SelectObject.argtypes = [ctypes.wintypes.HDC, ctypes.wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = ctypes.wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = [ctypes.wintypes.HGDIOBJ]
        gdi32.Rectangle.argtypes = [ctypes.wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gdi32.Ellipse.argtypes = [ctypes.wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gdi32.MoveToEx.argtypes = [ctypes.wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        gdi32.LineTo.argtypes = [ctypes.wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi32.SetBkMode.argtypes = [ctypes.wintypes.HDC, ctypes.c_int]
        gdi32.SetTextColor.argtypes = [ctypes.wintypes.HDC, ctypes.wintypes.COLORREF]
        kernel32.GetModuleHandleW.restype = ctypes.wintypes.HMODULE

        class _WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.wintypes.UINT),
                ("style", ctypes.wintypes.UINT),
                ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", ctypes.wintypes.HINSTANCE),
                ("hIcon", ctypes.wintypes.HICON),
                ("hCursor", ctypes.wintypes.HANDLE),
                ("hbrBackground", ctypes.wintypes.HBRUSH),
                ("lpszMenuName", ctypes.wintypes.LPCWSTR),
                ("lpszClassName", ctypes.wintypes.LPCWSTR),
                ("hIconSm", ctypes.wintypes.HICON),
            ]

        class_name = "SkyHighOverlayMarker"
        hinst = kernel32.GetModuleHandleW(None)
        color_key = 0x00030201  # RGB(1, 2, 3) transparent color key
        bg_brush = gdi32.CreateSolidBrush(color_key)

        if _OVERLAY_WNDPROC is None:
            wnd_proc_type = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t,
                ctypes.wintypes.HWND,
                ctypes.wintypes.UINT,
                ctypes.wintypes.WPARAM,
                ctypes.wintypes.LPARAM,
            )
            _OVERLAY_WNDPROC = wnd_proc_type(lambda h, m, w, l: user32.DefWindowProcW(h, m, w, l))

        if not _OVERLAY_CLASS_REGISTERED:
            wc = _WNDCLASSEXW(
                cbSize=ctypes.sizeof(_WNDCLASSEXW),
                style=0,
                lpfnWndProc=ctypes.cast(_OVERLAY_WNDPROC, ctypes.c_void_p),
                cbClsExtra=0,
                cbWndExtra=0,
                hInstance=hinst,
                hIcon=0,
                hCursor=0,
                hbrBackground=bg_brush,
                lpszMenuName=None,
                lpszClassName=class_name,
                hIconSm=0,
            )
            user32.RegisterClassExW(ctypes.byref(wc))
            _OVERLAY_CLASS_REGISTERED = True

        box_w, box_h = 340, 110
        cx, cy = 44, 55
        vx = user32.GetSystemMetrics(76)
        vy = user32.GetSystemMetrics(77)
        vw = max(200, user32.GetSystemMetrics(78))
        vh = max(200, user32.GetSystemMetrics(79))
        win_x = max(vx, min(vx + vw - box_w, int(screen_x) - cx))
        win_y = max(vy, min(vy + vh - box_h, int(screen_y) - cy))

        ex_style = 0x08000000 | 0x00080000 | 0x00000020 | 0x00000080 | 0x00000008
        # NOACTIVATE | LAYERED | TRANSPARENT | TOOLWINDOW | TOPMOST
        style = 0x80000000  # WS_POPUP
        hwnd = user32.CreateWindowExW(
            ex_style, class_name, "SkyHighMarker", style, win_x, win_y, box_w, box_h, 0, 0, hinst, 0
        )
        if not hwnd:
            gdi32.DeleteObject(bg_brush)
            return

        pen_outer = gdi32.CreatePen(0, 4, 0x0033FF33)  # green (BGR)
        pen_inner = gdi32.CreatePen(0, 2, 0x003333FF)  # red (BGR)
        dark_brush = gdi32.CreateSolidBrush(0x00181818)
        hdc = 0
        try:
            user32.SetLayeredWindowAttributes(hwnd, color_key, 240, 0x01 | 0x02)
            user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
            user32.UpdateWindow(hwnd)
            hdc = user32.GetDC(hwnd)
            gdi32.SelectObject(hdc, bg_brush)
            gdi32.Rectangle(hdc, 0, 0, box_w, box_h)

            null_brush = gdi32.GetStockObject(5)
            gdi32.SelectObject(hdc, null_brush)
            gdi32.SelectObject(hdc, pen_outer)
            gdi32.Ellipse(hdc, cx - 22, cy - 22, cx + 22, cy + 22)
            gdi32.SelectObject(hdc, pen_inner)
            gdi32.Ellipse(hdc, cx - 10, cy - 10, cx + 10, cy + 10)
            gdi32.MoveToEx(hdc, cx - 28, cy, None)
            gdi32.LineTo(hdc, cx + 29, cy)
            gdi32.MoveToEx(hdc, cx, cy - 28, None)
            gdi32.LineTo(hdc, cx, cy + 29)

            badge = f"({screen_x},{screen_y}) {prompt[:34]}"
            gdi32.SelectObject(hdc, dark_brush)
            gdi32.Rectangle(hdc, cx + 28, cy - 14, box_w - 4, cy + 14)
            gdi32.SetBkMode(hdc, 1)
            gdi32.SetTextColor(hdc, 0x00FFFFFF)
            rect = ctypes.wintypes.RECT(cx + 34, cy - 10, box_w - 8, cy + 12)
            user32.DrawTextW(hdc, badge, len(badge), ctypes.byref(rect), 0x00000020 | 0x00008000)

            msg = ctypes.wintypes.MSG()
            deadline = time.monotonic() + (duration_ms / 1000.0)
            while time.monotonic() < deadline:
                while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
                time.sleep(0.02)
        finally:
            if hdc:
                user32.ReleaseDC(hwnd, hdc)
            gdi32.DeleteObject(pen_outer)
            gdi32.DeleteObject(pen_inner)
            gdi32.DeleteObject(dark_brush)
            gdi32.DeleteObject(bg_brush)
            user32.DestroyWindow(hwnd)
    except Exception:
        return


def save_step_annotation(
    image_bytes: bytes,
    out_path: Path,
    norm_x: int,
    norm_y: int,
    origin_x: int,
    origin_y: int,
    region_w: int,
    region_h: int,
    prompt: str,
    screen_x: int,
    screen_y: int,
    total_ms: float,
    gpu_ms: float,
    uia_info: dict[str, Any] | None = None,
    executed: bool = False,
) -> Path:
    """Render prediction crosshair, optional UIA hit box, and prompt/latency HUD banner."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(image_bytes)) as im:
        rgb = im.convert("RGB")
    draw = ImageDraw.Draw(rgb)
    w, h = rgb.size

    if uia_info and uia_info.get("bbox"):
        bx1, by1, bx2, by2 = uia_info["bbox"]
        sx1 = round((bx1 - origin_x) * w / max(1, region_w))
        sy1 = round((by1 - origin_y) * h / max(1, region_h))
        sx2 = round((bx2 - origin_x) * w / max(1, region_w))
        sy2 = round((by2 - origin_y) * h / max(1, region_h))
        draw.rectangle((sx1, sy1, sx2, sy2), outline=(0, 230, 110), width=3)

    px = round(max(0, min(1000, norm_x)) * w / 1000.0)
    py = round(max(0, min(1000, norm_y)) * h / 1000.0)
    draw.ellipse((px - 16, py - 16, px + 16, py + 16), outline=(255, 220, 40), width=3)
    draw.ellipse((px - 6, py - 6, px + 6, py + 6), fill=(255, 50, 50))
    draw.line((px - 24, py, px + 24, py), fill=(255, 50, 50), width=2)
    draw.line((px, py - 24, px, py + 24), fill=(255, 50, 50), width=2)

    hit_txt = ""
    if uia_info and uia_info.get("name"):
        hit_txt = f" | UIA={uia_info['name'][:28]} ({uia_info.get('control_type', '')})"
    mode_txt = "CLICKED" if executed else "DRY-RUN"
    line1 = f"[{mode_txt}] {prompt[:90]}"
    line2 = f"norm=({norm_x},{norm_y}) screen=({screen_x},{screen_y}) gpu={gpu_ms:.0f}ms total={total_ms:.0f}ms{hit_txt}"

    banner_h = 38
    canvas = Image.new("RGB", (w, h + banner_h), color=(15, 23, 42))
    canvas.paste(rgb, (0, 0))
    cdraw = ImageDraw.Draw(canvas)
    cdraw.text((10, h + 4), line1, fill=(248, 250, 252))
    cdraw.text((10, h + 20), line2, fill=(148, 163, 184))
    canvas.save(out_path, format="PNG")
    return out_path


def write_visual_report(run_dir: Path, results: list[StepResult], server_url: str = "") -> Path:
    """Write metrics.json and a self-contained HTML gallery report for step-by-step inspection."""
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    gpu_vals = [r.gpu_infer_ms for r in results if not r.error]
    tot_vals = [r.total_ms for r in results if not r.error]
    kw_checks = [r.keyword_match for r in results if r.keyword_match is not None]
    summary = {
        "total_steps": len(results),
        "succeeded": sum(1 for r in results if not r.error and not r.aborted),
        "keyword_checked": len(kw_checks),
        "keyword_hits": sum(1 for x in kw_checks if x),
        "median_gpu_ms": round(statistics.median(gpu_vals), 1) if gpu_vals else 0.0,
        "median_total_ms": round(statistics.median(tot_vals), 1) if tot_vals else 0.0,
        "server_url": server_url,
        "steps": [asdict(r) for r in results],
    }
    (run_dir / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    cards: list[str] = []
    for r in results:
        if r.keyword_match is True:
            badge = '<span class="ok">UIA MATCH</span>'
        elif r.keyword_match is False:
            badge = '<span class="miss">UIA MISMATCH</span>'
        else:
            badge = '<span class="neutral">VISUAL CHECK</span>'
        mode_tag = "CLICKED" if r.executed else "DRY-RUN"
        cards.append(
            f"""
            <div class="card">
              <div class="meta">
                <div><strong>[{html.escape(r.scenario)}] Step {r.step_index}</strong> {badge} <span class="mode">{mode_tag}</span></div>
                <div class="prompt">{html.escape(r.prompt)}</div>
                <div class="stats">
                  scope=<code>{html.escape(r.scope)}</code> |
                  app=<code>{html.escape(r.app_label)}</code> |
                  norm=<code>({r.norm_x}, {r.norm_y})</code> |
                  screen=<code>({r.screen_x}, {r.screen_y})</code> |
                  gpu=<code>{r.gpu_infer_ms:.0f}ms</code> |
                  total=<code>{r.total_ms:.0f}ms</code> |
                  UIA hit=<code>{html.escape(r.uia_hit_name or 'N/A')}</code>
                </div>
              </div>
              <a href="{html.escape(r.image_rel)}" target="_blank">
                <img src="{html.escape(r.image_rel)}" alt="Step {r.step_index}" />
              </a>
            </div>
            """
        )

    hit_rate = (
        f"{summary['keyword_hits']}/{summary['keyword_checked']} ({100.0 * summary['keyword_hits'] / summary['keyword_checked']:.1f}%)"
        if summary["keyword_checked"]
        else "N/A (visual)"
    )
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Sky High v6 Unseen Evaluation Report</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #0f172a; color: #f8fafc; padding: 24px; }}
  h1 {{ margin-top: 0; }}
  .summary {{ display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 24px; }}
  .kpi {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 12px 18px; min-width: 150px; }}
  .kpi span {{ display: block; font-size: 12px; color: #94a3b8; }}
  .kpi strong {{ font-size: 20px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(480px, 1fr)); gap: 18px; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 10px; }}
  .prompt {{ margin: 6px 0; font-size: 15px; color: #e2e8f0; }}
  .stats {{ font-size: 12px; color: #94a3b8; line-height: 1.5; }}
  img {{ width: 100%; border-radius: 6px; border: 1px solid #475569; }}
  .ok {{ background: #065f46; color: #a7f3d0; padding: 2px 8px; border-radius: 999px; font-size: 11px; }}
  .miss {{ background: #7f1d1d; color: #fecaca; padding: 2px 8px; border-radius: 999px; font-size: 11px; }}
  .neutral {{ background: #1e3a8a; color: #bfdbfe; padding: 2px 8px; border-radius: 999px; font-size: 11px; }}
  .mode {{ background: #334155; color: #cbd5e1; padding: 2px 8px; border-radius: 999px; font-size: 11px; }}
</style>
</head>
<body>
  <h1>Sky High v6 — Unseen App Grounding Visual Report</h1>
  <div class="summary">
    <div class="kpi"><span>Total Steps</span><strong>{summary['total_steps']}</strong></div>
    <div class="kpi"><span>UIA Hit Rate</span><strong>{hit_rate}</strong></div>
    <div class="kpi"><span>Median GPU Inference</span><strong>{summary['median_gpu_ms']} ms</strong></div>
    <div class="kpi"><span>Median End-to-End</span><strong>{summary['median_total_ms']} ms</strong></div>
  </div>
  <div class="grid">
    {''.join(cards)}
  </div>
</body>
</html>
"""
    report_path = run_dir / "report.html"
    report_path.write_text(page, encoding="utf-8")
    return report_path


def _setup_charmap() -> dict[str, Any]:
    existing = _list_windows_by_class("#32770")
    proc = subprocess.Popen(["charmap.exe"])
    hwnd = _wait_for_new_window("#32770", existing, timeout_sec=10.0)
    if not hwnd:
        hwnd = _wait_for_new_matching_window(existing_hwnds=set(), title_needles=("character map",), timeout_sec=8.0)
    if hwnd:
        _prepare_window(hwnd, 120, 60, 740, 560)
        _force_foreground(hwnd)
    return {"proc": proc, "hwnd": hwnd}


def _setup_snipping() -> dict[str, Any]:
    existing = {h for h, *_ in _list_visible_windows()}
    proc = subprocess.Popen(["SnippingTool.exe"])
    hwnd = _wait_for_new_matching_window(existing_hwnds=existing, title_needles=("snipping tool",), timeout_sec=10.0)
    if hwnd:
        _prepare_window(hwnd, 180, 120, 560, 220)
        _force_foreground(hwnd)
    return {"proc": proc, "hwnd": hwnd}


def _wait_for_painted_window(hwnd: int, timeout_sec: float = 20.0, min_stddev: float = 12.0) -> bool:
    """Wait until a slow Chromium/Electron window finishes painting non-blank client content."""
    if sys.platform != "win32" or not hwnd:
        return False
    import ctypes
    import ctypes.wintypes

    deadline = time.monotonic() + timeout_sec
    rect = ctypes.wintypes.RECT()
    while time.monotonic() < deadline:
        try:
            ctypes.windll.user32.SetForegroundWindow(ctypes.wintypes.HWND(hwnd))
            if ctypes.windll.user32.GetWindowRect(ctypes.wintypes.HWND(hwnd), ctypes.byref(rect)):
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                if w >= 200 and h >= 150:
                    box = BoundingBox(
                        left=rect.left + int(w * 0.10),
                        top=rect.top + int(h * 0.18),
                        right=rect.left + int(w * 0.90),
                        bottom=rect.top + int(h * 0.90),
                    )
                    cap = capture_screen(region=box)
                    stat = ImageStat.Stat(cap.image.convert("L"))
                    if float(stat.stddev[0]) >= min_stddev:
                        time.sleep(0.35)
                        return True
        except Exception:
            pass
        time.sleep(0.45)
    return False


def _force_foreground(hwnd: int) -> None:
    """Bring hwnd visibly to foreground on Windows even when invoked from another console."""
    if sys.platform != "win32" or not hwnd:
        return
    import ctypes
    import ctypes.wintypes

    user32 = ctypes.windll.user32
    hwnd_t = ctypes.wintypes.HWND(hwnd)
    user32.ShowWindow(hwnd_t, 9)  # SW_RESTORE
    user32.SetWindowPos(hwnd_t, ctypes.wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002)  # TOPMOST
    user32.SetWindowPos(hwnd_t, ctypes.wintypes.HWND(-2), 0, 0, 0, 0, 0x0001 | 0x0002)  # NOTOPMOST
    user32.BringWindowToTop(hwnd_t)
    user32.SetForegroundWindow(hwnd_t)


def _setup_unseen_web() -> dict[str, Any]:
    minimize_all_windows()
    time.sleep(0.5)
    page = ensure_unseen_web_page()
    browsers = _discover_browsers()
    exe = next((p for name, p in browsers if name in ("Edge", "Chrome")), None)
    if exe is None:
        restore_all_windows()
        raise RuntimeError("No supported Chromium browser (Edge/Chrome) found for unseen-web scenario.")
    tmp_dir = tempfile.TemporaryDirectory(prefix="skyhigh_unseen_web_", ignore_cleanup_errors=True)
    existing = {h for h, *_ in _list_visible_windows()}
    proc = subprocess.Popen(
        [
            str(exe),
            f"--user-data-dir={tmp_dir.name}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "--disable-sync",
            "--force-renderer-accessibility",
            "--new-window",
            page.as_uri(),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    hwnd = _wait_for_new_matching_window(existing_hwnds=existing, title_needles=("checkout studio",), timeout_sec=30.0)
    if hwnd:
        _prepare_window(hwnd, 90, 35, 980, 650)
        _force_foreground(hwnd)
        _wait_for_uia_ready(hwnd, min_controls=12, max_depth=14, timeout_sec=15.0)
        _wait_for_painted_window(hwnd, timeout_sec=18.0, min_stddev=10.0)
        _force_foreground(hwnd)
    return {"proc": proc, "hwnd": hwnd, "tmp_dir": tmp_dir, "minimized": True}


def _setup_vscode() -> dict[str, Any]:
    code_cmd = shutil.which("code.cmd") or shutil.which("code")
    if not code_cmd:
        raise RuntimeError("VS Code executable (code.cmd) not found on PATH.")
    minimize_all_windows()
    time.sleep(0.5)
    _, ws_dir = ensure_v6_sandbox()
    code_exe = Path(code_cmd).resolve().parent.parent / "Code.exe"
    launch_bin = str(code_exe) if code_exe.exists() else code_cmd
    udir = tempfile.TemporaryDirectory(prefix="skyhigh_unseen_vsc_u_", ignore_cleanup_errors=True)
    edir = tempfile.TemporaryDirectory(prefix="skyhigh_unseen_vsc_e_", ignore_cleanup_errors=True)
    existing = {h for h, *_ in _list_visible_windows()}
    proc = subprocess.Popen(
        [
            launch_bin,
            "--new-window",
            "--force-renderer-accessibility",
            "--disable-workspace-trust",
            "--user-data-dir",
            udir.name,
            "--extensions-dir",
            edir.name,
            str(ws_dir),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_CREATE_NO_WINDOW,
    )
    hwnd = _wait_for_new_matching_window(existing_hwnds=existing, title_needles=("workspace",), timeout_sec=45.0)
    if hwnd:
        _prepare_window(hwnd, 60, 30, 1140, 670)
        _force_foreground(hwnd)
        _wait_for_painted_window(hwnd, timeout_sec=25.0, min_stddev=10.0)
        _force_foreground(hwnd)
    return {"proc": proc, "hwnd": hwnd, "udir": udir, "edir": edir, "minimized": True}


def _setup_search_open() -> dict[str, Any]:
    minimize_all_windows()
    time.sleep(0.8)
    return {"minimized": True}


def _teardown_generic(state: dict[str, Any]) -> None:
    if state.get("proc") is not None or state.get("hwnd"):
        _safe_terminate(state.get("proc"), int(state.get("hwnd") or 0))
    for k in ("tmp_dir", "udir", "edir"):
        if state.get(k) is not None:
            try:
                state[k].cleanup()
            except Exception:
                pass
    if state.get("minimized"):
        _press_key(_VK_ESCAPE)
        for title in ("character map",):
            for hwnd, *_rest in _list_visible_windows():
                if title in str(_rest[2]).lower():
                    _close_hwnd(hwnd)
        restore_all_windows()
        time.sleep(0.4)


def build_unseen_scenarios() -> dict[str, ScenarioSpec]:
    """Return built-in unseen multi-step Windows workflows (Task 1: open -> Task 2: use)."""
    return {
        "search-open": ScenarioSpec(
            name="search-open",
            title="Taskbar Search -> Open & Use Unseen App (Character Map)",
            description="Clicks Windows Search on taskbar, types Character Map, clicks result, and toggles Advanced view.",
            setup=_setup_search_open,
            teardown=_teardown_generic,
            steps=[
                StepSpec(
                    prompt="Click inside 'Type here to search'",
                    scope="screen",
                    wait_before_sec=0.5,
                    post_click_wait_sec=2.0,
                    type_after="Character Map",
                    expected_keywords=("search", "type here to search"),
                ),
                StepSpec(
                    prompt="Open 'Character Map' in Windows Search",
                    scope="screen",
                    wait_before_sec=2.8,
                    expected_keywords=("character map",),
                ),
                StepSpec(
                    prompt="Toggle the 'Advanced view' checkbox",
                    scope="foreground",
                    wait_before_sec=2.8,
                    expected_keywords=("advanced view",),
                ),
            ],
        ),
        "charmap": ScenarioSpec(
            name="charmap",
            title="Character Map (100% Unseen Win32 Dialog)",
            description="Tests visible checkboxes and buttons inside Character Map.",
            setup=_setup_charmap,
            teardown=_teardown_generic,
            steps=[
                StepSpec(
                    prompt="Toggle the 'Advanced view' checkbox",
                    scope="foreground",
                    wait_before_sec=0.8,
                    expected_keywords=("advanced view",),
                ),
                StepSpec(
                    prompt="Click the 'Select' button",
                    scope="foreground",
                    wait_before_sec=0.6,
                    expected_keywords=("select",),
                ),
                StepSpec(
                    prompt="Click the 'Copy' button",
                    scope="foreground",
                    wait_before_sec=0.5,
                    expected_keywords=("copy",),
                ),
            ],
        ),
        "snipping": ScenarioSpec(
            name="snipping",
            title="Snipping Tool (100% Unseen Win32 Toolbar)",
            description="Tests compact toolbar buttons in Windows Snipping Tool.",
            setup=_setup_snipping,
            teardown=_teardown_generic,
            steps=[
                StepSpec(
                    prompt="Click the 'Mode' button",
                    scope="foreground",
                    wait_before_sec=0.8,
                    expected_keywords=("mode",),
                ),
                StepSpec(
                    prompt="Click the 'Delay' button",
                    scope="foreground",
                    wait_before_sec=0.6,
                    expected_keywords=("delay",),
                ),
                StepSpec(
                    prompt="Click the 'Cancel' button",
                    scope="foreground",
                    wait_before_sec=0.6,
                    expected_keywords=("cancel",),
                ),
            ],
        ),
        "unseen-web": ScenarioSpec(
            name="unseen-web",
            title="Unseen Checkout Web Studio (Zero-Shot HTML Layout)",
            description="Tests a never-seen light/orange checkout page in Chromium.",
            setup=_setup_unseen_web,
            teardown=_teardown_generic,
            steps=[
                StepSpec(
                    prompt="Switch to the 'Annual Plan' tab",
                    scope="foreground",
                    wait_before_sec=0.8,
                    expected_keywords=("annual plan",),
                ),
                StepSpec(
                    prompt="Focus the 'Promo Code' input field",
                    scope="foreground",
                    wait_before_sec=0.5,
                    type_after="SKYHIGH6",
                    expected_keywords=("promo code",),
                ),
                StepSpec(
                    prompt="Toggle the 'Enable Priority Support' checkbox",
                    scope="foreground",
                    wait_before_sec=0.5,
                    expected_keywords=("priority support",),
                ),
                StepSpec(
                    prompt="Click the 'Apply Coupon' button",
                    scope="foreground",
                    wait_before_sec=0.5,
                    expected_keywords=("apply coupon",),
                ),
                StepSpec(
                    prompt="Click the 'Confirm Order' button",
                    scope="foreground",
                    wait_before_sec=0.5,
                    expected_keywords=("confirm order",),
                ),
            ],
        ),
        "vscode": ScenarioSpec(
            name="vscode",
            title="VS Code Sandbox (100% Unseen IDE)",
            description="Tests menu & sidebar buttons in a never-seen Visual Studio Code window.",
            setup=_setup_vscode,
            teardown=_teardown_generic,
            steps=[
                StepSpec(prompt="Click the 'File' menu item", scope="foreground", wait_before_sec=0.8, expected_keywords=("file",)),
                StepSpec(prompt="Click 'Search'", scope="foreground", wait_before_sec=0.6, expected_keywords=("search",)),
            ],
        ),
    }


def execute_step(
    capturer: Any,
    client: Any,
    scenario_name: str,
    step_idx: int,
    step: StepSpec,
    run_dir: Path,
    max_edge: int = 960,
    quality: int = 75,
    image_format: str = "jpeg",
    execute: bool = False,
    verify_uia: bool = True,
    overlay_ms: int = 650,
    pre_delay_sec: float = 0.0,
) -> StepResult:
    """Capture screen/foreground, ground prompt via Colab, show live overlay, and save annotated step."""
    wait_total = max(0.0, float(step.wait_before_sec) + float(pre_delay_sec))
    if wait_total > 0:
        time.sleep(wait_total)

    if is_escape_pressed():
        return StepResult(
            scenario=scenario_name,
            step_index=step_idx,
            prompt=step.prompt,
            scope=step.scope,
            app_label="aborted",
            norm_x=0,
            norm_y=0,
            screen_x=0,
            screen_y=0,
            cap_enc_ms=0.0,
            rtt_infer_ms=0.0,
            gpu_infer_ms=0.0,
            total_ms=0.0,
            payload_kb=0.0,
            executed=False,
            aborted=True,
            image_rel="",
            error="Aborted via Esc key",
        )

    t_start = time.perf_counter()
    region = None
    app_label = "screen"
    if step.scope == "foreground":
        win = get_foreground_window_info()
        if win is not None:
            region = win.bbox
            app_label = win.app_name or "foreground"

    t_cap = time.perf_counter()
    frame = capturer.grab_encoded(region=region, max_edge=max_edge, quality=quality, image_format=image_format)
    cap_enc_ms = (time.perf_counter() - t_cap) * 1000.0

    t_net = time.perf_counter()
    res = client.ground(step.prompt, frame.webp_bytes)
    rtt_infer_ms = (time.perf_counter() - t_net) * 1000.0
    total_ms = (time.perf_counter() - t_start) * 1000.0
    gpu_infer_ms = float(res.get("infer_ms", 0.0))

    nx = int(res["x"])
    ny = int(res["y"])
    sx, sy = map_norm_to_screen(nx, ny, frame.origin_x, frame.origin_y, frame.region_width, frame.region_height)

    uia_info = inspect_point_uia(sx, sy) if verify_uia else None
    uia_name = str(uia_info.get("name", "")) if uia_info else ""
    uia_type = str(uia_info.get("control_type", "")) if uia_info else ""
    kw_match: bool | None = None
    if step.expected_keywords and uia_info is not None:
        haystack = uia_name.lower()
        kw_match = any(k.lower() in haystack for k in step.expected_keywords)

    if overlay_ms > 0:
        show_target_overlay(sx, sy, prompt=step.prompt, duration_ms=overlay_ms)

    did_click = False
    if execute and not is_escape_pressed():
        send_win32_click(sx, sy)
        did_click = True
        if step.type_after:
            time.sleep(max(0.1, float(step.post_click_wait_sec)))
            _type_text(step.type_after, char_delay=0.02)
            if step.press_enter_after:
                _press_key(_VK_RETURN)

    img_rel = f"step_{scenario_name}_{step_idx:02d}.png"
    save_step_annotation(
        image_bytes=frame.webp_bytes,
        out_path=run_dir / img_rel,
        norm_x=nx,
        norm_y=ny,
        origin_x=frame.origin_x,
        origin_y=frame.origin_y,
        region_w=frame.region_width,
        region_h=frame.region_height,
        prompt=step.prompt,
        screen_x=sx,
        screen_y=sy,
        total_ms=total_ms,
        gpu_ms=gpu_infer_ms,
        uia_info=uia_info,
        executed=did_click,
    )

    return StepResult(
        scenario=scenario_name,
        step_index=step_idx,
        prompt=step.prompt,
        scope=step.scope,
        app_label=app_label,
        norm_x=nx,
        norm_y=ny,
        screen_x=sx,
        screen_y=sy,
        cap_enc_ms=round(cap_enc_ms, 1),
        rtt_infer_ms=round(rtt_infer_ms, 1),
        gpu_infer_ms=round(gpu_infer_ms, 1),
        total_ms=round(total_ms, 1),
        payload_kb=round(len(frame.webp_bytes) / 1024.0, 1),
        executed=did_click,
        aborted=False,
        image_rel=img_rel,
        uia_hit_name=uia_name,
        uia_hit_type=uia_type,
        keyword_match=kw_match,
    )


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live unseen-app grounding evaluator and visual debugger for Sky High.")
    parser.add_argument("--url", required=True, help="Cloudflare Tunnel URL from Colab.")
    parser.add_argument("--token", required=True, help="Bearer token printed by Colab server.")
    parser.add_argument("--prompt", default="", help="Single prompt to visually test on the active/desktop screen.")
    parser.add_argument("--steps", nargs="+", default=None, help="Sequence of prompts to run visually in order.")
    parser.add_argument(
        "--suite",
        default="",
        help="Run built-in unseen scenarios ('unseen' for all, or comma-separated: search-open,charmap,snipping,unseen-web,vscode).",
    )
    parser.add_argument("--interactive", action="store_true", help="Interactive visual prompt shell with live overlay + HTML report.")
    parser.add_argument("--scope", choices=("foreground", "screen"), default="foreground")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds before capture (handy for custom prompts to Alt+Tab).")
    parser.add_argument("--execute", action="store_true", help="Actually click predicted points via Win32 SendInput (default is dry-run).")
    parser.add_argument("--no-overlay", action="store_true", help="Disable on-screen transparent Win32 crosshair marker.")
    parser.add_argument("--overlay-ms", type=int, default=650, help="How long to display live on-screen crosshair marker (ms).")
    parser.add_argument("--no-verify-uia", action="store_true", help="Disable post-prediction UIA ControlFromPoint diagnostic.")
    parser.add_argument("--max-edge", type=int, default=960)
    parser.add_argument("--quality", type=int, default=75)
    parser.add_argument("--format", choices=("jpeg", "webp"), default="jpeg")
    parser.add_argument("--output-dir", type=Path, default=Path("data/unseen_eval"))
    parser.add_argument("--open-report", action="store_true", help="Open generated report.html in default browser after finishing.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    run_id = datetime.now(timezone.utc).strftime("run_%Y%m%dT%H%M%S")
    run_dir = Path(args.output_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    overlay_ms = 0 if args.no_overlay else max(0, args.overlay_ms)
    verify_uia = not args.no_verify_uia
    all_results: list[StepResult] = []

    with (
        FastScreenCapturer(prefer_dxcam=True, async_dxcam=True) as capturer,
        LiveGrounderClient(args.url, args.token) as client,
    ):
        print(f"Connected ({'WebSocket' if client._ws else 'HTTP'}) | Capture={capturer.backend_name} | ReportDir={run_dir}")

        if args.prompt or args.steps:
            prompts = list(args.steps or [])
            if args.prompt:
                prompts.insert(0, args.prompt)
            for idx, ptxt in enumerate(prompts, start=1):
                res = execute_step(
                    capturer=capturer,
                    client=client,
                    scenario_name="custom",
                    step_idx=idx,
                    step=StepSpec(prompt=ptxt, scope=args.scope, wait_before_sec=0.4),
                    run_dir=run_dir,
                    max_edge=args.max_edge,
                    quality=args.quality,
                    image_format=args.format,
                    execute=args.execute,
                    verify_uia=verify_uia,
                    overlay_ms=overlay_ms,
                    pre_delay_sec=args.delay if idx == 1 else 0.0,
                )
                all_results.append(res)
                print(
                    f"[custom #{idx}] '{ptxt}' -> norm=({res.norm_x},{res.norm_y}) "
                    f"screen=({res.screen_x},{res.screen_y}) gpu={res.gpu_infer_ms}ms "
                    f"total={res.total_ms}ms uia='{res.uia_hit_name}'"
                )
        elif args.suite:
            scenarios = build_unseen_scenarios()
            if args.suite.strip().lower() == "unseen":
                chosen = ["charmap", "snipping", "unseen-web", "search-open", "vscode"]
            else:
                chosen = [s.strip().lower() for s in args.suite.split(",") if s.strip()]
            for key in chosen:
                if key not in scenarios:
                    print(f"Unknown scenario '{key}'. Available: {list(scenarios.keys())}")
                    continue
                sc = scenarios[key]
                print(f"\n=== Scenario [{sc.name}]: {sc.title} ===")
                state: dict[str, Any] = {}
                try:
                    state = sc.setup()
                    for idx, step in enumerate(sc.steps, start=1):
                        res = execute_step(
                            capturer=capturer,
                            client=client,
                            scenario_name=sc.name,
                            step_idx=idx,
                            step=step,
                            run_dir=run_dir,
                            max_edge=args.max_edge,
                            quality=args.quality,
                            image_format=args.format,
                            execute=args.execute,
                            verify_uia=verify_uia,
                            overlay_ms=overlay_ms,
                        )
                        all_results.append(res)
                        print(
                            f"  [{sc.name} #{idx}] '{step.prompt}' -> ({res.norm_x},{res.norm_y}) "
                            f"screen=({res.screen_x},{res.screen_y}) total={res.total_ms}ms "
                            f"uia='{res.uia_hit_name}' match={res.keyword_match}"
                        )
                        if res.aborted:
                            break
                except Exception as exc:
                    print(f"  Scenario '{sc.name}' error: {exc}")
                finally:
                    sc.teardown(state)
                    time.sleep(0.4)
        else:
            print("Interactive visual mode: enter prompt (prefix with 'screen:' for full screen), or 'quit' to build report.")
            idx = 1
            while True:
                try:
                    line = input("sky-high-eval> ").strip()
                except EOFError:
                    break
                if not line or line.lower() in {"q", "quit", "exit"}:
                    break
                step_scope = args.scope
                ptxt = line
                if line.lower().startswith("screen:"):
                    step_scope = "screen"
                    ptxt = line.split(":", 1)[1].strip()
                res = execute_step(
                    capturer=capturer,
                    client=client,
                    scenario_name="interactive",
                    step_idx=idx,
                    step=StepSpec(prompt=ptxt, scope=step_scope, wait_before_sec=0.0),
                    run_dir=run_dir,
                    max_edge=args.max_edge,
                    quality=args.quality,
                    image_format=args.format,
                    execute=args.execute,
                    verify_uia=verify_uia,
                    overlay_ms=overlay_ms,
                    pre_delay_sec=args.delay,
                )
                all_results.append(res)
                print(
                    f"  [interactive #{idx}] ({res.norm_x},{res.norm_y}) screen=({res.screen_x},{res.screen_y}) "
                    f"gpu={res.gpu_infer_ms}ms total={res.total_ms}ms uia='{res.uia_hit_name}'"
                )
                idx += 1

    report_path = write_visual_report(run_dir, all_results, server_url=args.url)
    print(f"\nVisual report written: {report_path}")
    if args.open_report and all_results and sys.platform == "win32":
        os.startfile(str(report_path.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
