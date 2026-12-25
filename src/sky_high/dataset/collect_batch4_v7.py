"""Automated Batch 4 (v7) multi-app collector: richer browser forms/icons, desktop/taskbar icons, and cleaned seed."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterable, Sequence

from sky_high.capture import enable_dpi_awareness
from sky_high.dataset.collect_batch1 import (
    _VK_CONTROL,
    _VK_ESCAPE,
    _VK_LWIN,
    _VK_MENU,
    _VK_RETURN,
    _close_hwnd,
    _list_windows_by_class,
    _prepare_window,
    _press_combo,
    _press_key,
    _type_text,
    _wait_for_new_window,
)
from sky_high.dataset.collect_batch3_v6 import (
    _CREATE_NO_WINDOW,
    _VK_PAGEDOWN,
    _discover_browsers,
    _list_visible_windows,
    _safe_terminate,
    _wait_for_new_matching_window,
    _wait_for_uia_ready,
)
from sky_high.dataset.schema import RawSample
from sky_high.dataset.uia_harvester import (
    harvest_window,
    minimize_all_windows,
    restore_all_windows,
)
from sky_high.dataset.v7_sandbox_pages import ensure_v7_sandbox
from sky_high.unseen_eval import _force_foreground, _wait_for_painted_window

_TASKBAR_NAME_TOKENS = (
    "action center",
    "running window",
    "type here to search",
    "task view",
    "show hidden icons",
    "system clock",
    "search highlights",
    "speakers",
    "battery",
)


def _is_taskbar_control(sample: RawSample) -> bool:
    name_l = sample.control_name.lower()
    if sample.control_name.strip() == "Start" and sample.app_name.lower() != "startmenuexperiencehost.exe":
        return True
    return any(tok in name_l for tok in _TASKBAR_NAME_TOKENS)


def sanitize_and_seed_raw_v7(
    source_dir: Path = Path("data/raw_v6"),
    target_dir: Path = Path("data/raw_v7"),
    drop_sessions: frozenset[str] = frozenset({"harv_20261221T142117_6fdb5e"}),
) -> dict[str, int]:
    """Seed target_dir from source_dir once while purging broken frames and fixing Taskbar app tags."""
    source_dir = Path(source_dir)
    target_dir = Path(target_dir)
    target_records = target_dir / "records.jsonl"
    if target_records.exists():
        count = sum(1 for line in target_records.read_text(encoding="utf-8").splitlines() if line.strip())
        return {"existing": count, "dropped": 0, "retagged_taskbar": 0}

    src_records = source_dir / "records.jsonl"
    if not src_records.exists():
        target_dir.mkdir(parents=True, exist_ok=True)
        return {"existing": 0, "dropped": 0, "retagged_taskbar": 0}

    (target_dir / "images").mkdir(parents=True, exist_ok=True)
    kept: list[RawSample] = []
    dropped = 0
    retagged = 0
    copied_imgs: set[str] = set()

    for line in src_records.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        sample = RawSample.model_validate_json(line)
        if sample.session_id in drop_sessions:
            dropped += 1
            continue
        if _is_taskbar_control(sample) and (
            sample.app_name.lower() != "explorer.exe" or "taskbar" not in sample.window_title.lower()
        ):
            sample = sample.model_copy(update={"app_name": "explorer.exe", "window_title": "Windows Taskbar"})
            retagged += 1
        src_img = source_dir / sample.image_path
        if src_img.exists() and sample.image_path not in copied_imgs:
            dst_img = target_dir / sample.image_path
            dst_img.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_img, dst_img)
            copied_imgs.add(sample.image_path)
        kept.append(sample)

    target_records.write_text(
        "\n".join(json.dumps(s.model_dump(mode="json"), ensure_ascii=False) for s in kept) + ("\n" if kept else ""),
        encoding="utf-8",
    )
    return {"existing": len(kept), "dropped": dropped, "retagged_taskbar": retagged}


def _collect_v7_browsers(output_dir: Path, html_pages: Sequence[Path], timeout_sec: float = 28.0) -> int:
    """Capture Edge, Chrome, and Opera GX across rich forms, icon toolbars, multi-tabs, and dark studios."""
    total = 0
    browsers = _discover_browsers()
    print(f"[1/5] Harvesting v7 Chromium browsers ({[b[0] for b in browsers]})...")
    geometries = (
        (25, 15, 1180, 690),
        (0, 0, 820, 680),
        (460, 20, 880, 680),
        (100, 35, 1120, 670),
    )

    minimize_all_windows()
    try:
        time.sleep(0.5)
        for browser_name, exe in browsers:
            with tempfile.TemporaryDirectory(
                prefix=f"skyhigh_v7_{browser_name.lower()}_", ignore_cleanup_errors=True
            ) as tmp_dir:
                existing = {h for h, *_ in _list_visible_windows()}
                # Open first two pages as multi-tab browser chrome diversity
                cmd = [
                    str(exe),
                    f"--user-data-dir={tmp_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-gpu",
                    "--disable-sync",
                    "--force-renderer-accessibility",
                    "--new-window",
                    html_pages[0].as_uri(),
                    html_pages[1].as_uri(),
                ]
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                hwnd = _wait_for_new_matching_window(
                    existing_hwnds=existing,
                    title_needles=("skyhighv7",),
                    class_names=(),
                    timeout_sec=timeout_sec,
                )
                if not hwnd:
                    print(f"      (Skipping {browser_name}: isolated window did not appear within {timeout_sec:.0f}s)")
                    _safe_terminate(proc, 0)
                    continue
                try:
                    for idx, page in enumerate(html_pages):
                        x, y, w, h = geometries[idx % len(geometries)]
                        _prepare_window(hwnd, x, y, w, h)
                        _force_foreground(hwnd)
                        if idx > 0:
                            _press_combo(_VK_CONTROL, ord("L"))
                            time.sleep(0.18)
                            _type_text(page.as_uri(), char_delay=0.004)
                            _press_key(_VK_RETURN)
                            time.sleep(0.75)
                        _wait_for_painted_window(hwnd, timeout_sec=12.0, min_stddev=8.0)
                        ready = _wait_for_uia_ready(hwnd, min_controls=10, max_depth=14, timeout_sec=12.0)
                        print(f"      {browser_name} page {idx + 1}/{len(html_pages)}: {ready} UIA controls")
                        is_full = idx in (len(html_pages) - 1, len(html_pages) - 2)
                        total += len(
                            harvest_window(
                                target="foreground",
                                output_dir=output_dir,
                                full_screen=is_full,
                                max_depth=14,
                                max_elements=110,
                                include_taskbar=True,
                            )
                        )
                finally:
                    _safe_terminate(proc, hwnd)
                    time.sleep(0.4)
    finally:
        restore_all_windows()
        time.sleep(0.5)
    print(f"      -> {total} v7 browser controls captured.")
    return total


def _collect_calculator_all_modes(output_dir: Path) -> int:
    """Capture Calculator across Standard, Scientific, Graphing, Programmer, and Date Calculation."""
    total = 0
    print("[2/5] Harvesting Calculator across all modes & screen positions...")
    existing = _list_windows_by_class("ApplicationFrameWindow")
    proc = subprocess.Popen(["calc.exe"])
    hwnd = _wait_for_new_matching_window(
        existing_hwnds=existing,
        title_needles=("calculator",),
        class_names=("ApplicationFrameWindow",),
        timeout_sec=15.0,
    )
    if not hwnd:
        _safe_terminate(proc, 0)
        return 0

    modes = (
        ("Standard", (_VK_MENU, ord("1")), (40, 30, 380, 560), False),
        ("Scientific", (_VK_MENU, ord("2")), (760, 35, 480, 620), False),
        ("Graphing", (_VK_MENU, ord("3")), (120, 40, 540, 620), False),
        ("GraphingFull", (_VK_MENU, ord("3")), (860, 30, 460, 640), True),
        ("Programmer", (_VK_MENU, ord("4")), (360, 50, 520, 630), False),
        ("DateCalc", (_VK_MENU, ord("5")), (620, 50, 440, 580), True),
    )
    try:
        _force_foreground(hwnd)
        _wait_for_uia_ready(hwnd, min_controls=12, max_depth=10, timeout_sec=12.0)
        for _name, shortcut, (x, y, w, h), full_flag in modes:
            _prepare_window(hwnd, x, y, w, h)
            _force_foreground(hwnd)
            _press_combo(*shortcut)
            time.sleep(0.85)
            _wait_for_uia_ready(hwnd, min_controls=8, max_depth=10, timeout_sec=8.0)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=full_flag,
                    max_depth=10,
                    max_elements=100,
                    include_taskbar=True,
                )
            )
    finally:
        _safe_terminate(proc, hwnd)
        time.sleep(0.4)
    print(f"      -> {total} Calculator controls captured.")
    return total


def _collect_charmap_and_taskmgr(output_dir: Path) -> int:
    """Capture Character Map (collapsed & Advanced) and Task Manager (Performance tab)."""
    total = 0
    print("[3/5] Harvesting Character Map + Task Manager (Performance)...")
    # Character Map
    ex_cm = _list_windows_by_class("#32770")
    cm_proc = subprocess.Popen(["charmap.exe"])
    cm_hwnd = _wait_for_new_window("#32770", ex_cm, timeout_sec=10.0)
    if cm_hwnd:
        try:
            for idx, (x, y, w, h, full_flag) in enumerate(((90, 50, 740, 560, False), (520, 60, 760, 580, True))):
                _prepare_window(cm_hwnd, x, y, w, h)
                _force_foreground(cm_hwnd)
                if idx == 1:
                    _press_combo(_VK_MENU, ord("A"))
                    time.sleep(0.5)
                _wait_for_uia_ready(cm_hwnd, min_controls=8, max_depth=8, timeout_sec=8.0)
                total += len(
                    harvest_window(
                        target="foreground",
                        output_dir=output_dir,
                        full_screen=full_flag,
                        max_depth=8,
                        max_elements=80,
                        include_taskbar=True,
                    )
                )
        finally:
            _safe_terminate(cm_proc, cm_hwnd)
            time.sleep(0.3)

    # Task Manager (may require UAC elevation on non-admin shells) -> skip cleanly if WinError 740
    ex_tm = {h for h, *_ in _list_visible_windows()}
    try:
        tm_proc = subprocess.Popen(["Taskmgr.exe"])
    except OSError:
        tm_proc = None
    tm_hwnd = (
        _wait_for_new_matching_window(existing_hwnds=ex_tm, title_needles=("task manager",), timeout_sec=12.0)
        if tm_proc is not None
        else 0
    )
    if tm_hwnd:
        try:
            _prepare_window(tm_hwnd, 100, 35, 980, 640)
            _force_foreground(tm_hwnd)
            time.sleep(1.0)
            _press_combo(_VK_CONTROL, 0x09)  # Ctrl+Tab -> Performance
            time.sleep(0.9)
            _wait_for_uia_ready(tm_hwnd, min_controls=8, max_depth=10, timeout_sec=8.0)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=10,
                    max_elements=90,
                )
            )
            _prepare_window(tm_hwnd, 200, 45, 1040, 650)
            _force_foreground(tm_hwnd)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=True,
                    max_depth=10,
                    max_elements=90,
                    include_taskbar=True,
                )
            )
        finally:
            _safe_terminate(tm_proc, tm_hwnd)
            time.sleep(0.3)
    elif tm_proc is not None:
        _safe_terminate(tm_proc, 0)
    print(f"      -> {total} Character Map + Task Manager controls captured.")
    return total


def _collect_powershell(output_dir: Path) -> int:
    """Capture clean non-elevated Windows PowerShell console windows."""
    total = 0
    print("[3b/5] Harvesting Windows PowerShell...")
    ex_ps = {h for h, *_ in _list_visible_windows()}
    ps_proc = subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NoExit", "-Command", "Write-Output 'SkyHigh v7 Terminal Sample'"]
    )
    ps_hwnd = _wait_for_new_matching_window(existing_hwnds=ex_ps, title_needles=("powershell",), timeout_sec=10.0)
    if ps_hwnd:
        try:
            for x, y, w, h, full_flag in ((70, 40, 820, 520, False), (320, 50, 900, 560, True)):
                _prepare_window(ps_hwnd, x, y, w, h)
                _force_foreground(ps_hwnd)
                time.sleep(0.6)
                total += len(
                    harvest_window(
                        target="foreground",
                        output_dir=output_dir,
                        full_screen=full_flag,
                        max_depth=8,
                        max_elements=60,
                        include_taskbar=True,
                    )
                )
        finally:
            _safe_terminate(ps_proc, ps_hwnd)
            time.sleep(0.3)
    else:
        _safe_terminate(ps_proc, 0)
    print(f"      -> {total} PowerShell controls captured.")
    return total


def _collect_settings_extra(output_dir: Path) -> int:
    """Capture additional Windows Settings subpages (Apps, Storage, Privacy, Ease of Access)."""
    total = 0
    print("[4/5] Harvesting extra Windows Settings pages...")
    uris = (
        "ms-settings:appsfeatures",
        "ms-settings:storagesense",
        "ms-settings:privacy",
        "ms-settings:easeofaccess-display",
        "ms-settings:powersleep",
    )
    hwnd = 0
    try:
        for idx, uri in enumerate(uris):
            ex = _list_windows_by_class("ApplicationFrameWindow")
            subprocess.Popen(["cmd.exe", "/c", "start", "", uri], creationflags=_CREATE_NO_WINDOW)
            if not hwnd:
                hwnd = _wait_for_new_matching_window(
                    existing_hwnds=ex, title_needles=("settings",), class_names=("ApplicationFrameWindow",), timeout_sec=15.0
                )
            else:
                time.sleep(1.4)
            if not hwnd:
                break
            _prepare_window(hwnd, 80 + idx * 25, 25, 1040, 660)
            _force_foreground(hwnd)
            _wait_for_uia_ready(hwnd, min_controls=10, max_depth=12, timeout_sec=10.0)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=(idx % 2 == 1),
                    max_depth=12,
                    max_elements=100,
                    include_taskbar=True,
                )
            )
    finally:
        if hwnd:
            _close_hwnd(hwnd)
            time.sleep(0.4)
    print(f"      -> {total} extra Settings controls captured.")
    return total


def _collect_desktop_start_icons(output_dir: Path) -> int:
    """Capture extra Desktop, Taskbar, and Start Menu app-icon views."""
    total = 0
    print("[5/5] Harvesting Desktop, Taskbar & Start Menu app icons...")
    total += len(
        harvest_window(
            target="desktop",
            output_dir=output_dir,
            full_screen=True,
            max_depth=10,
            max_elements=130,
            minimize_others=True,
            settle_sec=0.9,
        )
    )
    minimize_all_windows()
    try:
        time.sleep(0.7)
        _press_key(_VK_LWIN)
        time.sleep(1.5)
        for pg in range(3):
            total += len(
                harvest_window(
                    target="start",
                    output_dir=output_dir,
                    full_screen=(pg % 2 == 1),
                    max_depth=10,
                    max_elements=110,
                    include_taskbar=True,
                )
            )
            _press_key(_VK_PAGEDOWN)
            time.sleep(0.6)
        _press_key(_VK_ESCAPE)
        time.sleep(0.3)
    finally:
        restore_all_windows()
        time.sleep(0.4)
    print(f"      -> {total} Desktop/Start/Taskbar icon controls captured.")
    return total


def collect_batch4_v7(
    output_dir: Path = Path("data/raw_v7"),
    seed_from: Path | None = Path("data/raw_v6"),
    stages: set[str] | None = None,
    browser_timeout_sec: float = 28.0,
) -> dict[str, int]:
    """Run automated Batch 4 multi-app, browser-form, and icon collection for Sky High v7."""
    if sys.platform != "win32":
        raise RuntimeError("Batch 4 Windows collector requires Windows.")

    enable_dpi_awareness()
    output_dir = Path(output_dir)
    if seed_from is not None:
        seed_info = sanitize_and_seed_raw_v7(source_dir=seed_from, target_dir=output_dir)
        print(f"Seeded {output_dir}: {seed_info}")

    html_pages = ensure_v7_sandbox()
    selected = stages or {"browsers", "calc", "apps", "ps", "settings", "icons"}
    summary: dict[str, int] = {}

    if "browsers" in selected:
        summary["browsers"] = _collect_v7_browsers(output_dir, html_pages, timeout_sec=browser_timeout_sec)
    if "calc" in selected:
        summary["calculator"] = _collect_calculator_all_modes(output_dir)
    if "apps" in selected:
        summary["charmap_taskmgr"] = _collect_charmap_and_taskmgr(output_dir)
    if "ps" in selected:
        summary["powershell"] = _collect_powershell(output_dir)
    if "settings" in selected:
        summary["settings_extra"] = _collect_settings_extra(output_dir)
    if "icons" in selected:
        summary["desktop_start_icons"] = _collect_desktop_start_icons(output_dir)
    return summary


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Sky High v7 browser, icon, and multi-app dataset.")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw_v7"))
    parser.add_argument("--seed-from", type=Path, default=Path("data/raw_v6"))
    parser.add_argument("--no-seed", action="store_true")
    parser.add_argument("--only", default="", help="Comma-separated stages: browsers,calc,apps,ps,settings,icons")
    parser.add_argument("--browser-timeout", type=float, default=28.0)
    args = parser.parse_args(list(argv) if argv is not None else None)

    stages = {s.strip().lower() for s in args.only.split(",") if s.strip()} if args.only.strip() else None
    summary = collect_batch4_v7(
        output_dir=args.output_dir,
        seed_from=None if args.no_seed else args.seed_from,
        stages=stages,
        browser_timeout_sec=args.browser_timeout,
    )
    print(f"Batch 4 v7 collection complete: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
