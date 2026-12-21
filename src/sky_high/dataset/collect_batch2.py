"""Automated Batch 2 multi-geometry Windows 10 dataset collector for Sky High.

Collects visually diverse states across varying window positions, sizes, folders,
ribbon tabs, Start Menu, Search queries, and Notepad menus/dialogs to prevent
coordinate memorization.
"""

from __future__ import annotations

import argparse
import ctypes
import subprocess
import sys
import time
from pathlib import Path
from typing import Iterable

from sky_high.capture import enable_dpi_awareness, get_foreground_window_info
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
from sky_high.dataset.uia_harvester import (
    harvest_window,
    minimize_all_windows,
    restore_all_windows,
)

_VK_PAGEDOWN = 0x22

_EXPLORER_GEOMETRIES = (
    (40, 20, 1060, 660),
    (0, 0, 680, 680),
    (660, 0, 680, 680),
    (150, 50, 940, 580),
)

_NOTEPAD_GEOMETRIES = (
    (60, 30, 880, 560),
    (20, 20, 640, 640),
    (520, 40, 760, 520),
    (200, 90, 940, 580),
)

_SEARCH_QUERIES = (
    "notepad",
    "file explorer",
    "calculator",
    "settings",
    "command prompt",
    "paint",
    "task manager",
    "control panel",
    "edge",
    "downloads",
    "apps: notepad",
    "documents: readme",
)


def _collect_home_and_start(output_dir: Path) -> int:
    total = 0
    print("[1/4] Harvesting Desktop, Taskbar, and Start Menu states...")
    total += len(
        harvest_window(
            target="desktop",
            output_dir=output_dir,
            full_screen=True,
            max_depth=10,
            max_elements=120,
            minimize_others=True,
            settle_sec=0.9,
        )
    )

    minimize_all_windows()
    try:
        time.sleep(0.7)
        _press_key(_VK_LWIN)
        time.sleep(1.4)
        total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=10,
                max_elements=90,
            )
        )
        _press_key(_VK_PAGEDOWN)
        time.sleep(0.6)
        total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=10,
                max_elements=90,
            )
        )
        _press_key(_VK_ESCAPE)
        time.sleep(0.3)
    finally:
        restore_all_windows()
        time.sleep(0.5)
    print(f"      -> {total} controls captured.")
    return total


def _collect_search_states(output_dir: Path) -> int:
    total = 0
    print(f"[2/4] Harvesting Windows Search across {len(_SEARCH_QUERIES) + 1} states...")
    minimize_all_windows()
    try:
        time.sleep(0.7)
        _press_combo(_VK_LWIN, ord("S"))
        time.sleep(2.6)
        total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=12,
                max_elements=60,
            )
        )
        for query in _SEARCH_QUERIES:
            _press_combo(_VK_CONTROL, ord("A"))
            time.sleep(0.06)
            _type_text(query, char_delay=0.015)
            time.sleep(1.25)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=12,
                    max_elements=60,
                )
            )
        _press_key(_VK_ESCAPE)
        time.sleep(0.2)
        _press_key(_VK_ESCAPE)
    finally:
        restore_all_windows()
        time.sleep(0.5)
    print(f"      -> {total} controls captured.")
    return total


def _collect_explorer_states(output_dir: Path) -> int:
    total = 0
    print("[3/4] Harvesting File Explorer across varied window geometries, folders, and ribbons...")
    folders = (
        None,
        "shell:MyComputerFolder",
        "shell:Desktop",
        "shell:Downloads",
        "shell:Personal",
        "shell:My Pictures",
    )
    ribbons = (None, ord("H"), ord("S"), ord("V"))

    existing = _list_windows_by_class("CabinetWClass")
    subprocess.Popen(["explorer.exe"])
    hwnd = _wait_for_new_window("CabinetWClass", existing, timeout_sec=5.0)
    try:
        for idx, folder in enumerate(folders):
            x, y, w, h = _EXPLORER_GEOMETRIES[idx % len(_EXPLORER_GEOMETRIES)]
            _prepare_window(hwnd, x, y, w, h)
            if folder is not None:
                _press_combo(_VK_MENU, ord("D"))
                time.sleep(0.2)
                _type_text(folder, char_delay=0.01)
                _press_key(_VK_RETURN)
                time.sleep(1.2)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=10,
                    max_elements=80,
                )
            )
            ribbon_key = ribbons[idx % len(ribbons)]
            if ribbon_key is not None:
                _press_combo(_VK_MENU, ribbon_key)
                time.sleep(0.5)
                total += len(
                    harvest_window(
                        target="foreground",
                        output_dir=output_dir,
                        full_screen=False,
                        max_depth=10,
                        max_elements=80,
                    )
                )
    finally:
        if hwnd:
            _close_hwnd(hwnd)
            time.sleep(0.5)
    print(f"      -> {total} controls captured.")
    return total


def _collect_notepad_states(output_dir: Path) -> int:
    total = 0
    print("[4/4] Harvesting Notepad across varied geometries, menus, and dialogs...")
    existing_notepad = _list_windows_by_class("Notepad")
    proc = subprocess.Popen(["notepad.exe"])
    hwnd = _wait_for_new_window("Notepad", existing_notepad, timeout_sec=5.0)
    try:
        # Cycle window geometries + menus
        menu_keys = (None, ord("F"), ord("E"), ord("O"), ord("V"), ord("H"))
        for idx, menu_key in enumerate(menu_keys):
            x, y, w, h = _NOTEPAD_GEOMETRIES[idx % len(_NOTEPAD_GEOMETRIES)]
            _prepare_window(hwnd, x, y, w, h)
            if idx == 0:
                _type_text("Sky High Batch 2 training note.", char_delay=0.01)
                time.sleep(0.2)
            if menu_key is not None:
                _press_combo(_VK_MENU, menu_key)
                time.sleep(0.6)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=8,
                    max_elements=60,
                )
            )
            if menu_key is not None:
                _press_key(_VK_ESCAPE)
                time.sleep(0.25)

        # Capture modal #32770 dialogs (Find, Replace, Save As)
        dialog_triggers = (
            ("Find", (_VK_CONTROL, ord("F"))),
            ("Replace", (_VK_CONTROL, ord("H"))),
            ("Save As", (_VK_CONTROL, ord("S"))),
        )
        for label, combo in dialog_triggers:
            _prepare_window(hwnd, 140, 70, 860, 560)
            existing_dialogs = _list_windows_by_class("#32770")
            _press_combo(*combo)
            dlg_hwnd = _wait_for_new_window("#32770", existing_dialogs, timeout_sec=3.0)
            if dlg_hwnd:
                ctypes.windll.user32.SetForegroundWindow(dlg_hwnd)
                time.sleep(0.6)
                total += len(
                    harvest_window(
                        target="foreground",
                        output_dir=output_dir,
                        full_screen=False,
                        max_depth=10,
                        max_elements=70,
                    )
                )
                _close_hwnd(dlg_hwnd)
                time.sleep(0.35)
            else:
                print(f"      (Note: '{label}' dialog did not appear within timeout)")
    finally:
        if hwnd:
            _close_hwnd(hwnd)
            time.sleep(0.4)
            fg_close = get_foreground_window_info()
            if fg_close is not None and fg_close.title.strip() == "Notepad":
                _press_combo(_VK_MENU, ord("N"))
                time.sleep(0.3)
        if proc.poll() is None:
            proc.terminate()
    print(f"      -> {total} controls captured.")
    return total


def collect_batch2(output_dir: Path = Path("data/raw")) -> dict[str, int]:
    """Collect diverse multi-geometry Batch 2 training samples on Windows 10."""
    if sys.platform != "win32":
        raise RuntimeError("Batch 2 Windows collector requires Windows.")

    enable_dpi_awareness()
    output_dir = Path(output_dir)
    return {
        "home_and_start": _collect_home_and_start(output_dir),
        "windows_search": _collect_search_states(output_dir),
        "file_explorer": _collect_explorer_states(output_dir),
        "notepad": _collect_notepad_states(output_dir),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Sky High Batch 2 multi-geometry dataset.")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    args = parser.parse_args(list(argv) if argv is not None else None)

    summary = collect_batch2(output_dir=args.output_dir)
    print(f"Batch 2 collection complete: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
