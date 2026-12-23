"""Automated Batch 3 (v6) multi-app Windows 10 dataset collector with slow-startup polling."""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterable, Sequence

from sky_high.capture import enable_dpi_awareness, get_foreground_window_info
from sky_high.dataset.collect_batch1 import (
    _VK_CONTROL,
    _VK_ESCAPE,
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
from sky_high.dataset.schema import BoundingBox
from sky_high.dataset.uia_harvester import (
    extract_uia_controls,
    harvest_window,
    minimize_all_windows,
    restore_all_windows,
)
from sky_high.dataset.v6_sandbox_pages import ensure_v6_sandbox

_VK_PAGEDOWN = 0x22
_VK_TAB = 0x09
_VK_SHIFT = 0x10
_VK_COMMA = 0xBC

_CREATE_NO_WINDOW = 0x08000000


def _list_visible_windows() -> list[tuple[int, int, str, str, BoundingBox]]:
    """Return list of (hwnd, pid, class_name, title, bbox) for all visible top-level windows."""
    user32 = ctypes.windll.user32
    items: list[tuple[int, int, str, str, BoundingBox]] = []
    enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        rect = ctypes.wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        if rect.right - rect.left < 200 or rect.bottom - rect.top < 150:
            return True
        title_len = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(title_len + 1)
        if title_len > 0:
            user32.GetWindowTextW(hwnd, title_buf, title_len + 1)
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls_buf, 128)
        pid = ctypes.wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        items.append(
            (
                int(hwnd),
                int(pid.value),
                cls_buf.value,
                title_buf.value,
                BoundingBox(left=rect.left, top=rect.top, right=rect.right, bottom=rect.bottom),
            )
        )
        return True

    user32.EnumWindows(enum_proc_type(_cb), 0)
    return items


def _wait_for_new_matching_window(
    existing_hwnds: set[int],
    title_needles: Sequence[str] = (),
    class_names: Sequence[str] = (),
    target_pid: int = 0,
    timeout_sec: float = 25.0,
) -> int:
    """Wait patiently (handles slow browser/Electron launches) for a newly spawned window."""
    needles = [n.lower() for n in title_needles if n]
    classes = set(class_names)
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        for hwnd, pid, cls_name, title, _bbox in _list_visible_windows():
            if hwnd in existing_hwnds:
                continue
            if classes and cls_name not in classes:
                continue
            if target_pid and pid == target_pid:
                return hwnd
            if needles and any(n in title.lower() for n in needles):
                return hwnd
            if not needles and not target_pid:
                return hwnd
        time.sleep(0.35)
    return 0


def _wait_for_uia_ready(
    hwnd: int,
    min_controls: int = 8,
    max_depth: int = 12,
    timeout_sec: float = 15.0,
) -> int:
    """Poll UIA until slow-rendering Chromium/XAML/Electron trees expose interactive elements."""
    import uiautomation as auto

    deadline = time.monotonic() + timeout_sec
    best_count = 0
    while time.monotonic() < deadline:
        try:
            ctypes.windll.user32.SetForegroundWindow(ctypes.wintypes.HWND(hwnd))
            with auto.UIAutomationInitializerInThread():
                ctrl = auto.ControlFromHandle(hwnd)
                rect = getattr(ctrl, "BoundingRectangle", None)
                if rect is not None and rect.right > rect.left and rect.bottom > rect.top:
                    cap_box = BoundingBox(
                        left=int(rect.left),
                        top=int(rect.top),
                        right=int(rect.right),
                        bottom=int(rect.bottom),
                    )
                    found = extract_uia_controls(ctrl, capture_bbox=cap_box, max_depth=max_depth, max_elements=60)
                    best_count = max(best_count, len(found))
                    if len(found) >= min_controls:
                        time.sleep(0.25)
                        return len(found)
        except Exception:
            pass
        time.sleep(0.5)
    return best_count


def _safe_terminate(proc: subprocess.Popen[bytes] | None, hwnd: int = 0) -> None:
    if hwnd:
        _close_hwnd(hwnd)
        time.sleep(0.5)
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()


def seed_raw_v6(source_dir: Path = Path("data/raw"), target_dir: Path = Path("data/raw_v6")) -> int:
    """Copy clean existing v5 raw records/images into target_dir if target records.jsonl does not yet exist."""
    source_dir = Path(source_dir)
    target_dir = Path(target_dir)
    target_records = target_dir / "records.jsonl"
    if target_records.exists():
        return sum(1 for line in target_records.read_text(encoding="utf-8").splitlines() if line.strip())

    src_records = source_dir / "records.jsonl"
    if not src_records.exists():
        target_dir.mkdir(parents=True, exist_ok=True)
        return 0

    (target_dir / "images").mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_records, target_records)
    src_imgs = source_dir / "images"
    if src_imgs.exists():
        for img in src_imgs.iterdir():
            if img.is_file():
                shutil.copy2(img, target_dir / "images" / img.name)
    return sum(1 for line in target_records.read_text(encoding="utf-8").splitlines() if line.strip())


def _discover_browsers() -> list[tuple[str, Path]]:
    """Return installed Chromium browsers with safe executable paths."""
    candidates = [
        ("Edge", Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")),
        ("Edge", Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe")),
        ("Chrome", Path("C:/Program Files/Google/Chrome/Application/chrome.exe")),
        ("OperaGX", Path(os.path.expandvars("%LOCALAPPDATA%/Programs/Opera GX/opera.exe"))),
    ]
    seen_names: set[str] = set()
    found: list[tuple[str, Path]] = []
    for label, exe in candidates:
        if label not in seen_names and exe.exists():
            seen_names.add(label)
            found.append((label, exe))
    return found


def _collect_isolated_browsers(output_dir: Path, html_pages: Sequence[Path], timeout_sec: float = 25.0) -> int:
    """Launch browsers with isolated temp profiles + renderer accessibility and harvest DOM + chrome."""
    total = 0
    browsers = _discover_browsers()
    print(f"[1/5] Harvesting isolated Chromium browsers ({[b[0] for b in browsers]})...")
    geometries = (
        (20, 15, 1180, 690),
        (0, 0, 760, 700),
        (520, 25, 820, 680),
    )

    for browser_name, exe in browsers:
        with tempfile.TemporaryDirectory(
            prefix=f"skyhigh_{browser_name.lower()}_", ignore_cleanup_errors=True
        ) as tmp_dir:
            existing_hwnds = {h for h, *_ in _list_visible_windows()}
            first_url = html_pages[0].as_uri()
            cmd = [
                str(exe),
                f"--user-data-dir={tmp_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-sync",
                "--disable-features=TranslateUI",
                "--force-renderer-accessibility",
                "--new-window",
                first_url,
            ]
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            hwnd = _wait_for_new_matching_window(
                existing_hwnds=existing_hwnds,
                title_needles=("skyhigh",),
                class_names=(),
                timeout_sec=timeout_sec,
            )
            if not hwnd:
                print(f"      (Skipping {browser_name}: isolated window did not appear within {timeout_sec:.0f}s)")
                _safe_terminate(proc, 0)
                continue

            try:
                for page_idx, page_path in enumerate(html_pages):
                    x, y, w, h = geometries[page_idx % len(geometries)]
                    _prepare_window(hwnd, x, y, w, h)
                    if page_idx > 0:
                        _press_combo(_VK_CONTROL, ord("L"))
                        time.sleep(0.2)
                        _type_text(page_path.as_uri(), char_delay=0.004)
                        _press_key(_VK_RETURN)
                        time.sleep(0.7)

                    ready_cnt = _wait_for_uia_ready(hwnd, min_controls=10, max_depth=14, timeout_sec=15.0)
                    print(f"      {browser_name} page {page_idx + 1}/{len(html_pages)}: UIA ready ({ready_cnt} visible)")
                    total += len(
                        harvest_window(
                            target="foreground",
                            output_dir=output_dir,
                            full_screen=(page_idx == len(html_pages) - 1),
                            max_depth=14,
                            max_elements=110,
                            include_taskbar=True,
                        )
                    )
            finally:
                _safe_terminate(proc, hwnd)
                time.sleep(0.4)
    print(f"      -> {total} browser controls captured.")
    return total


def _collect_calculator(output_dir: Path) -> int:
    """Harvest Windows Calculator across Standard, Scientific, and Programmer modes."""
    total = 0
    print("[2/5] Harvesting Windows Calculator modes...")
    existing = _list_windows_by_class("ApplicationFrameWindow")
    proc = subprocess.Popen(["calc.exe"])
    hwnd = _wait_for_new_matching_window(
        existing_hwnds=existing,
        title_needles=("calculator",),
        class_names=("ApplicationFrameWindow",),
        timeout_sec=15.0,
    )
    if not hwnd:
        print("      (Skipping Calculator: window did not appear)")
        _safe_terminate(proc, 0)
        return 0

    modes = (
        ("Standard", (_VK_MENU, ord("1")), (40, 30, 380, 560), False),
        ("Scientific", (_VK_MENU, ord("2")), (820, 40, 460, 620), False),
        ("Programmer", (_VK_MENU, ord("3")), (280, 60, 480, 620), True),
    )
    try:
        _wait_for_uia_ready(hwnd, min_controls=18, max_depth=10, timeout_sec=12.0)
        for _mode_name, shortcut, (x, y, w, h), full_flag in modes:
            _prepare_window(hwnd, x, y, w, h)
            _press_combo(*shortcut)
            time.sleep(0.8)
            _wait_for_uia_ready(hwnd, min_controls=18, max_depth=10, timeout_sec=10.0)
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


def _collect_windows_settings(output_dir: Path) -> int:
    """Harvest non-sensitive Windows Settings XAML pages."""
    total = 0
    print("[3/5] Harvesting Windows Settings (Display, Colors, Taskbar, Sound, Multitasking)...")
    uris = (
        "ms-settings:display",
        "ms-settings:colors",
        "ms-settings:taskbar",
        "ms-settings:sound",
        "ms-settings:multitasking",
    )
    geometries = (
        (60, 25, 980, 650),
        (160, 40, 1080, 670),
        (20, 20, 860, 640),
    )

    hwnd = 0
    try:
        for idx, uri in enumerate(uris):
            existing = _list_windows_by_class("ApplicationFrameWindow")
            subprocess.Popen(["cmd.exe", "/c", "start", "", uri], creationflags=_CREATE_NO_WINDOW)
            if not hwnd:
                hwnd = _wait_for_new_matching_window(
                    existing_hwnds=existing,
                    title_needles=("settings",),
                    class_names=("ApplicationFrameWindow",),
                    timeout_sec=15.0,
                )
            else:
                time.sleep(1.3)
            if not hwnd:
                print(f"      (Settings did not open for {uri})")
                break
            x, y, w, h = geometries[idx % len(geometries)]
            _prepare_window(hwnd, x, y, w, h)
            _wait_for_uia_ready(hwnd, min_controls=10, max_depth=12, timeout_sec=12.0)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=(idx == len(uris) - 1),
                    max_depth=12,
                    max_elements=100,
                    include_taskbar=True,
                )
            )
            if idx % 2 == 0:
                _press_key(_VK_PAGEDOWN)
                time.sleep(0.5)
                total += len(
                    harvest_window(
                        target="foreground",
                        output_dir=output_dir,
                        full_screen=False,
                        max_depth=12,
                        max_elements=100,
                    )
                )
    finally:
        if hwnd:
            _close_hwnd(hwnd)
            time.sleep(0.4)
    print(f"      -> {total} Settings controls captured.")
    return total


def _collect_control_panel(output_dir: Path) -> int:
    """Harvest Control Panel classic Win32 links."""
    total = 0
    print("[4/6] Harvesting Control Panel...")
    cp_commands = (
        ["control.exe"],
        ["control.exe", "/name", "Microsoft.ProgramsAndFeatures"],
        ["control.exe", "/name", "Microsoft.EaseOfAccessCenter"],
    )
    existing_cp = _list_windows_by_class("CabinetWClass")
    subprocess.Popen(cp_commands[0])
    cp_hwnd = _wait_for_new_matching_window(
        existing_hwnds=existing_cp,
        title_needles=("control panel",),
        class_names=("CabinetWClass",),
        timeout_sec=12.0,
    )
    if cp_hwnd:
        try:
            _prepare_window(cp_hwnd, 90, 35, 980, 640)
            _wait_for_uia_ready(cp_hwnd, min_controls=10, max_depth=10, timeout_sec=10.0)
            total += len(
                harvest_window(target="foreground", output_dir=output_dir, full_screen=False, max_depth=10, max_elements=100)
            )
            for cmd in cp_commands[1:]:
                subprocess.Popen(cmd)
                time.sleep(1.5)
                _wait_for_uia_ready(cp_hwnd, min_controls=8, max_depth=10, timeout_sec=10.0)
                total += len(
                    harvest_window(target="foreground", output_dir=output_dir, full_screen=False, max_depth=10, max_elements=100)
                )
        finally:
            _close_hwnd(cp_hwnd)
            time.sleep(0.4)
    print(f"      -> {total} Control Panel controls captured.")
    return total


def _collect_vscode(output_dir: Path, workspace_dir: Path) -> int:
    """Harvest isolated VS Code workspace views using Code.exe directly when available."""
    total = 0
    print("[5/6] Harvesting isolated VS Code...")
    code_cmd = shutil.which("code.cmd") or shutil.which("code")
    if not code_cmd:
        print("      (Skipping VS Code: executable not found)")
        return 0

    code_exe = Path(code_cmd).resolve().parent.parent / "Code.exe"
    launch_bin = str(code_exe) if code_exe.exists() else code_cmd

    with tempfile.TemporaryDirectory(
        prefix="skyhigh_vscode_user_", ignore_cleanup_errors=True
    ) as udir, tempfile.TemporaryDirectory(
        prefix="skyhigh_vscode_ext_", ignore_cleanup_errors=True
    ) as edir:
        existing_code = {h for h, *_ in _list_visible_windows()}
        proc = subprocess.Popen(
            [
                launch_bin,
                "--new-window",
                "--force-renderer-accessibility",
                "--disable-workspace-trust",
                "--user-data-dir",
                udir,
                "--extensions-dir",
                edir,
                str(workspace_dir),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        code_hwnd = _wait_for_new_matching_window(
            existing_hwnds=existing_code,
            title_needles=("visual studio code", "workspace"),
            class_names=("Chrome_WidgetWin_1",),
            timeout_sec=45.0,
        )
        if code_hwnd:
            try:
                views = (
                    ((30, 20, 1140, 680), None, False),
                    ((30, 20, 1140, 680), (_VK_CONTROL, _VK_SHIFT, ord("F")), False),
                    ((70, 30, 1160, 680), (_VK_CONTROL, _VK_COMMA), True),
                )
                _wait_for_uia_ready(code_hwnd, min_controls=10, max_depth=12, timeout_sec=20.0)
                for (x, y, w, h), shortcut, full_flag in views:
                    _prepare_window(code_hwnd, x, y, w, h)
                    if shortcut is not None:
                        _press_combo(*shortcut)
                        time.sleep(1.2)
                    _wait_for_uia_ready(code_hwnd, min_controls=8, max_depth=12, timeout_sec=10.0)
                    total += len(
                        harvest_window(
                            target="foreground",
                            output_dir=output_dir,
                            full_screen=full_flag,
                            max_depth=12,
                            max_elements=100,
                            include_taskbar=True,
                        )
                    )
            finally:
                _safe_terminate(proc, code_hwnd)
                time.sleep(0.8)
        else:
            print("      (Skipping VS Code: window did not appear within 45s)")
            _safe_terminate(proc, 0)
    print(f"      -> {total} VS Code controls captured.")
    return total


def _collect_fullscreen_multiwindow(output_dir: Path, html_pages: Sequence[Path], workspace_dir: Path) -> int:
    """Capture full-screen multi-window scenes + Taskbar for --scope screen grounding."""
    total = 0
    print("[5/5] Harvesting full-screen tiled multi-window scenes + Taskbar...")
    minimize_all_windows()
    try:
        time.sleep(0.6)
        # Pair 1: Edge (left) + Notepad (right)
        browsers = _discover_browsers()
        edge_exe = next((exe for name, exe in browsers if name == "Edge"), None)
        with tempfile.TemporaryDirectory(
            prefix="skyhigh_multi_edge_", ignore_cleanup_errors=True
        ) as tmp_dir:
            edge_proc = None
            edge_hwnd = 0
            note_proc = None
            note_hwnd = 0
            try:
                existing_note = _list_windows_by_class("Notepad")
                note_proc = subprocess.Popen(["notepad.exe", str(workspace_dir / "notes.txt")])
                note_hwnd = _wait_for_new_window("Notepad", existing_note, timeout_sec=10.0)
                if note_hwnd:
                    _prepare_window(note_hwnd, 720, 20, 630, 670)

                if edge_exe is not None:
                    existing_edge = {h for h, *_ in _list_visible_windows()}
                    edge_proc = subprocess.Popen(
                        [
                            str(edge_exe),
                            f"--user-data-dir={tmp_dir}",
                            "--no-first-run",
                            "--no-default-browser-check",
                            "--force-renderer-accessibility",
                            "--new-window",
                            html_pages[1].as_uri(),
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    edge_hwnd = _wait_for_new_matching_window(
                        existing_hwnds=existing_edge,
                        title_needles=("skyhigh",),
                        class_names=("Chrome_WidgetWin_1",),
                        timeout_sec=25.0,
                    )
                    if edge_hwnd:
                        _prepare_window(edge_hwnd, 10, 20, 700, 670)
                        _wait_for_uia_ready(edge_hwnd, min_controls=10, max_depth=14, timeout_sec=15.0)
                        total += len(
                            harvest_window(
                                target="foreground",
                                output_dir=output_dir,
                                full_screen=True,
                                max_depth=14,
                                max_elements=110,
                                include_taskbar=True,
                            )
                        )
                if note_hwnd:
                    _prepare_window(note_hwnd, 720, 20, 630, 670)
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
                _safe_terminate(edge_proc, edge_hwnd)
                _safe_terminate(note_proc, note_hwnd)
                time.sleep(0.4)

        # Pair 2: Clean File Explorer (v6_sandbox/workspace) + Calculator
        exp_proc = None
        exp_hwnd = 0
        calc_proc = None
        calc_hwnd = 0
        try:
            existing_exp = _list_windows_by_class("CabinetWClass")
            exp_proc = subprocess.Popen(["explorer.exe", str(workspace_dir)])
            exp_hwnd = _wait_for_new_window("CabinetWClass", existing_exp, timeout_sec=12.0)
            if exp_hwnd:
                _prepare_window(exp_hwnd, 15, 25, 860, 650)

            existing_calc = _list_windows_by_class("ApplicationFrameWindow")
            calc_proc = subprocess.Popen(["calc.exe"])
            calc_hwnd = _wait_for_new_matching_window(
                existing_hwnds=existing_calc,
                title_needles=("calculator",),
                class_names=("ApplicationFrameWindow",),
                timeout_sec=15.0,
            )
            if calc_hwnd:
                _prepare_window(calc_hwnd, 900, 30, 420, 620)
                _wait_for_uia_ready(calc_hwnd, min_controls=18, max_depth=10, timeout_sec=10.0)
                total += len(
                    harvest_window(
                        target="foreground",
                        output_dir=output_dir,
                        full_screen=True,
                        max_depth=10,
                        max_elements=100,
                        include_taskbar=True,
                    )
                )
            if exp_hwnd:
                _prepare_window(exp_hwnd, 15, 25, 860, 650)
                total += len(
                    harvest_window(
                        target="foreground",
                        output_dir=output_dir,
                        full_screen=True,
                        max_depth=10,
                        max_elements=100,
                        include_taskbar=True,
                    )
                )
        finally:
            _safe_terminate(calc_proc, calc_hwnd)
            _safe_terminate(exp_proc, exp_hwnd)
            time.sleep(0.4)
    finally:
        restore_all_windows()
        time.sleep(0.5)
    print(f"      -> {total} multi-window full-screen controls captured.")
    return total


def collect_batch3_v6(
    output_dir: Path = Path("data/raw_v6"),
    seed_from_raw: Path | None = Path("data/raw"),
    stages: set[str] | None = None,
    browser_timeout_sec: float = 25.0,
) -> dict[str, int]:
    """Run automated Batch 3 multi-app collection for Sky High v6."""
    if sys.platform != "win32":
        raise RuntimeError("Batch 3 Windows collector requires Windows.")

    enable_dpi_awareness()
    output_dir = Path(output_dir)
    if seed_from_raw is not None:
        seeded = seed_raw_v6(source_dir=seed_from_raw, target_dir=output_dir)
        print(f"Seeded {output_dir} with {seeded} baseline raw controls.")

    html_pages, workspace_dir = ensure_v6_sandbox()
    selected = stages or {"browsers", "calc", "settings", "control", "vscode", "fullscreen"}
    summary: dict[str, int] = {}

    if "browsers" in selected:
        summary["browsers"] = _collect_isolated_browsers(
            output_dir=output_dir,
            html_pages=html_pages,
            timeout_sec=browser_timeout_sec,
        )
    if "calc" in selected:
        summary["calculator"] = _collect_calculator(output_dir=output_dir)
    if "settings" in selected:
        summary["settings"] = _collect_windows_settings(output_dir=output_dir)
    if "control" in selected or "system" in selected:
        summary["control_panel"] = _collect_control_panel(output_dir=output_dir)
    if "vscode" in selected or "system" in selected:
        summary["vscode"] = _collect_vscode(output_dir=output_dir, workspace_dir=workspace_dir)
    if "fullscreen" in selected:
        summary["fullscreen_multiwindow"] = _collect_fullscreen_multiwindow(
            output_dir=output_dir,
            html_pages=html_pages,
            workspace_dir=workspace_dir,
        )
    return summary


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Sky High v6 multi-app dataset on Windows 10.")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw_v6"))
    parser.add_argument(
        "--seed-from",
        type=Path,
        default=Path("data/raw"),
        help="Optional existing raw dir to seed into output-dir once if records.jsonl doesn't exist.",
    )
    parser.add_argument(
        "--no-seed",
        action="store_true",
        help="Skip seeding from existing data/raw.",
    )
    parser.add_argument(
        "--only",
        default="",
        help="Comma-separated stages to run (browsers,calc,settings,control,vscode,fullscreen). Default: all.",
    )
    parser.add_argument(
        "--browser-timeout",
        type=float,
        default=25.0,
        help="Max seconds to wait for slow browser launch before falling back cleanly.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    stages = {s.strip().lower() for s in args.only.split(",") if s.strip()} if args.only.strip() else None
    summary = collect_batch3_v6(
        output_dir=args.output_dir,
        seed_from_raw=None if args.no_seed else args.seed_from,
        stages=stages,
        browser_timeout_sec=args.browser_timeout,
    )
    print(f"Batch 3 v6 collection complete: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
