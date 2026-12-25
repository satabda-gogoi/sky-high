"""Automated Windows UI Automation (UIA) tree harvester for zero-manual-labeling datasets."""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from sky_high.capture import (
    _get_process_name,
    capture_screen,
    enable_dpi_awareness,
    get_foreground_window_info,
    remap_bbox_to_crop,
)
from sky_high.dataset.schema import BoundingBox, RawSample

INTERACTIVE_CONTROL_TYPES = frozenset(
    {
        "ButtonControl",
        "CheckBoxControl",
        "ComboBoxControl",
        "EditControl",
        "HyperlinkControl",
        "ListItemControl",
        "MenuItemControl",
        "RadioButtonControl",
        "SplitButtonControl",
        "TabItemControl",
        "TreeItemControl",
    }
)


def minimize_all_windows() -> None:
    """Minimize all open desktop windows via Shell.Application COM (Windows only)."""
    if sys.platform != "win32":
        return
    import comtypes.client  # type: ignore[import-not-found]

    shell = comtypes.client.CreateObject("Shell.Application")
    shell.MinimizeAll()


def restore_all_windows() -> None:
    """Restore previously minimized desktop windows via Shell.Application COM."""
    if sys.platform != "win32":
        return
    import comtypes.client  # type: ignore[import-not-found]

    shell = comtypes.client.CreateObject("Shell.Application")
    shell.UndoMinimizeAll()


def _clean_uia_text(text: str) -> str:
    """Strip invisible Unicode format marks (e.g. U+2060 word joiner) and normalize spacing."""
    for ch in ("\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u2060", "\ufeff"):
        text = text.replace(ch, "")
    return " ".join(text.split())


def extract_uia_controls(
    root_control: object,
    capture_bbox: BoundingBox,
    max_depth: int = 8,
    max_elements: int = 80,
    min_size_px: int = 6,
) -> list[dict[str, object]]:
    """Walk a UIA subtree breadth-first (BFS) and return deduplicated interactive controls."""
    results: list[dict[str, object]] = []
    seen_labels: set[tuple[str, str, int, int, int, int]] = set()
    seen_boxes: set[tuple[int, int, int, int]] = set()
    queue: deque[tuple[object, int]] = deque([(root_control, 0)])
    capture_area = max(1, capture_bbox.area)

    while queue and len(results) < max_elements:
        ctrl, depth = queue.popleft()
        if depth > max_depth:
            continue

        try:
            control_type = getattr(ctrl, "ControlTypeName", "") or ""
            raw_name = getattr(ctrl, "Name", "") or ""
            raw_auto_id = getattr(ctrl, "AutomationId", "") or ""
            name = _clean_uia_text(raw_name)
            automation_id = _clean_uia_text(raw_auto_id)
            is_enabled = bool(getattr(ctrl, "IsEnabled", True))
            is_offscreen = bool(getattr(ctrl, "IsOffscreen", False))
            rect = getattr(ctrl, "BoundingRectangle", None)
        except Exception:
            continue

        if (
            control_type in INTERACTIVE_CONTROL_TYPES
            and is_enabled
            and not is_offscreen
            and (name or automation_id)
            and rect is not None
        ):
            try:
                raw_box = BoundingBox(
                    left=int(rect.left),
                    top=int(rect.top),
                    right=int(rect.right),
                    bottom=int(rect.bottom),
                )
            except ValueError:
                raw_box = None

            if raw_box is not None:
                local_box = remap_bbox_to_crop(raw_box, capture_bbox)
                if (
                    local_box is not None
                    and local_box.width >= min_size_px
                    and local_box.height >= min_size_px
                ):
                    # Skip full-window wrappers unless it's an interactive EditControl
                    if control_type != "EditControl" and local_box.area >= 0.95 * capture_area:
                        local_box = None

                if local_box is not None:
                    label = name or automation_id
                    box_key = (local_box.left, local_box.top, local_box.right, local_box.bottom)
                    dedup_key = (control_type, label, *box_key)
                    if dedup_key not in seen_labels and box_key not in seen_boxes:
                        seen_labels.add(dedup_key)
                        seen_boxes.add(box_key)
                        results.append(
                            {
                                "control_name": label,
                                "control_type": control_type,
                                "automation_id": automation_id,
                                "bbox": local_box,
                            }
                        )

        if depth < max_depth:
            try:
                children = ctrl.GetChildren()
            except Exception:
                children = []
            for child in children:
                queue.append((child, depth + 1))

    return results


def _resolve_target_controls(
    auto: object,
    target: str,
) -> tuple[list[object], str, str, BoundingBox | None, float]:
    """Find target UIA root control(s) and window metadata."""
    if target == "desktop":
        roots: list[object] = []
        root = auto.GetRootControl()
        for win in root.GetChildren():
            cls = getattr(win, "ClassName", "") or ""
            if cls in ("Progman", "WorkerW", "Shell_TrayWnd"):
                roots.append(win)
        if not roots:
            roots.append(root)
        return roots, "explorer.exe", "Desktop & Taskbar", None, 1.0

    if target == "taskbar":
        tray = auto.Control(ClassName="Shell_TrayWnd")
        if tray.Exists(0.5, 0.1):
            rect = getattr(tray, "BoundingRectangle", None)
            bbox = (
                BoundingBox(left=rect.left, top=rect.top, right=rect.right, bottom=rect.bottom)
                if rect is not None and rect.right > rect.left and rect.bottom > rect.top
                else None
            )
            return [tray], "explorer.exe", "Taskbar", bbox, 1.0
        raise RuntimeError("Windows Taskbar (Shell_TrayWnd) was not found.")

    if target == "start":
        root = auto.GetRootControl()
        for win in root.GetChildren():
            win_name = (getattr(win, "Name", "") or "").strip()
            pid = int(getattr(win, "ProcessId", 0) or 0)
            proc_name = _get_process_name(pid).lower() if pid else ""
            if proc_name == "startmenuexperiencehost.exe" or win_name == "Start":
                rect = getattr(win, "BoundingRectangle", None)
                bbox = (
                    BoundingBox(left=rect.left, top=rect.top, right=rect.right, bottom=rect.bottom)
                    if rect is not None and rect.right > rect.left and rect.bottom > rect.top
                    else None
                )
                return [win], "StartMenuExperienceHost.exe", "Start", bbox, 1.0
        start_ctrl = auto.Control(Name="Start")
        if start_ctrl.Exists(0.5, 0.1):
            return [start_ctrl], "StartMenuExperienceHost.exe", "Start", None, 1.0
        raise RuntimeError("Windows Start Menu window was not found.")

    if target == "foreground":
        fg = get_foreground_window_info()
        ctrl = auto.GetForegroundControl()
        if fg is not None:
            return [ctrl], fg.app_name, fg.title, fg.bbox, fg.dpi_scale
        return [ctrl], "", getattr(ctrl, "Name", "") or "Foreground", None, 1.0

    # Substring title match among top-level windows
    root = auto.GetRootControl()
    needle = target.lower()
    for win in root.GetChildren():
        win_name = getattr(win, "Name", "") or ""
        if needle in win_name.lower():
            rect = getattr(win, "BoundingRectangle", None)
            bbox = None
            if rect is not None and rect.right > rect.left and rect.bottom > rect.top:
                bbox = BoundingBox(left=rect.left, top=rect.top, right=rect.right, bottom=rect.bottom)
            return [win], "", win_name, bbox, 1.0
    raise RuntimeError(f"No top-level window matching '{target}' was found.")


def harvest_window(
    target: str = "foreground",
    output_dir: Path = Path("data/raw"),
    full_screen: bool = False,
    max_depth: int = 8,
    max_elements: int = 80,
    minimize_others: bool = False,
    settle_sec: float = 0.6,
    include_taskbar: bool = False,
) -> list[RawSample]:
    """Capture one screenshot and extract labeled UIA controls into RawSample JSONL."""
    if sys.platform != "win32":
        raise RuntimeError("Windows UIA harvester requires Windows.")

    import uiautomation as auto

    enable_dpi_awareness()
    output_dir = Path(output_dir)
    images_dir = output_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    records_path = output_dir / "records.jsonl"

    did_minimize = False
    try:
        if minimize_others:
            minimize_all_windows()
            did_minimize = True
            time.sleep(settle_sec)

        with auto.UIAutomationInitializerInThread():
            ctrls, app_name, window_title, window_bbox, dpi_scale = _resolve_target_controls(auto, target)
            ctrl_sources: list[tuple[object, str, str]] = [
                (ctrl, app_name, window_title) for ctrl in ctrls
            ]
            if include_taskbar and full_screen and target not in ("desktop", "taskbar"):
                tray = auto.Control(ClassName="Shell_TrayWnd")
                if tray.Exists(0.2, 0.05):
                    ctrl_sources.append((tray, "explorer.exe", "Windows Taskbar"))
            capture_region = None if (full_screen or window_bbox is None) else window_bbox
            cap = capture_screen(region=capture_region)
            cap_bbox = BoundingBox(
                left=cap.origin_x,
                top=cap.origin_y,
                right=cap.origin_x + cap.width,
                bottom=cap.origin_y + cap.height,
            )
            controls: list[dict[str, object]] = []
            for ctrl, src_app, src_title in ctrl_sources:
                remaining = max_elements - len(controls)
                if remaining <= 0:
                    break
                extracted = extract_uia_controls(
                    ctrl,
                    capture_bbox=cap_bbox,
                    max_depth=max_depth,
                    max_elements=remaining,
                )
                for item in extracted:
                    item["app_name"] = src_app
                    item["window_title"] = src_title
                controls.extend(extracted)
    finally:
        if did_minimize:
            restore_all_windows()

    session_id = f"harv_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
    rel_image_path = f"images/{session_id}.png"
    cap.image.save(output_dir / rel_image_path, format="PNG")
    timestamp_utc = datetime.now(timezone.utc).isoformat()

    samples: list[RawSample] = []
    with records_path.open("a", encoding="utf-8") as fh:
        for idx, item in enumerate(controls):
            bbox: BoundingBox = item["bbox"]  # type: ignore[assignment]
            sample = RawSample(
                sample_id=f"{session_id}_{idx:03d}",
                session_id=session_id,
                timestamp_utc=timestamp_utc,
                source_mode="uia_harvester",
                image_path=rel_image_path,
                image_width=cap.width,
                image_height=cap.height,
                origin_x=cap.origin_x,
                origin_y=cap.origin_y,
                dpi_scale=dpi_scale,
                app_name=str(item.get("app_name", app_name)),
                window_title=str(item.get("window_title", window_title)),
                window_bbox=window_bbox,
                control_name=str(item["control_name"]),
                control_type=str(item["control_type"]),
                automation_id=str(item["automation_id"]),
                bbox=bbox,
                click_point=bbox.center,
            )
            fh.write(sample.model_dump_json() + "\n")
            samples.append(sample)

    return samples


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Harvest labeled Windows UIA controls for Sky High.")
    parser.add_argument(
        "--target",
        default="foreground",
        help="Target to harvest: 'foreground', 'desktop', or a window title substring.",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--full-screen", action="store_true", help="Capture full monitor instead of window crop.")
    parser.add_argument("--max-depth", type=int, default=8)
    parser.add_argument("--max-elements", type=int, default=80)
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds to wait before capture.")
    parser.add_argument(
        "--minimize-others",
        action="store_true",
        help="Minimize open windows before capture and restore afterward (recommended for desktop).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.delay > 0:
        print(f"Focusing target '{args.target}' in {args.delay:.1f}s...")
        time.sleep(args.delay)

    samples = harvest_window(
        target=args.target,
        output_dir=args.output_dir,
        full_screen=args.full_screen,
        max_depth=args.max_depth,
        max_elements=args.max_elements,
        minimize_others=args.minimize_others,
    )
    print(f"Harvested {len(samples)} labeled controls into {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
