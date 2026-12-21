"""Automated Batch 1 Windows 10 dataset collector for Sky High.

Captures clean multi-state screenshots and UIA ground-truth labels across:
1. Windows 10 Home Screen (Desktop + Taskbar) with open windows auto-minimized
2. Windows Search (Win+S initial + typed queries)
3. File Explorer (Home/Quick Access + Desktop folder view, cleanly sized & focused)
4. Notepad (main editor + File menu + Edit menu + Save As dialog, closed without saving)
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import subprocess
import sys
import time
from pathlib import Path
from typing import Iterable

from sky_high.capture import enable_dpi_awareness, get_foreground_window_info
from sky_high.dataset.uia_harvester import (
    harvest_window,
    minimize_all_windows,
    restore_all_windows,
)

_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_WM_CLOSE = 0x0010
_SW_RESTORE = 9

_VK_RETURN = 0x0D
_VK_CONTROL = 0x11
_VK_MENU = 0x12  # Alt
_VK_ESCAPE = 0x1B
_VK_LWIN = 0x5B


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.wintypes.DWORD), ("union", _INPUT_UNION)]


def _send_vk(vk: int, key_up: bool = False) -> None:
    flags = _KEYEVENTF_KEYUP if key_up else 0
    inp = _INPUT(type=_INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags)))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _press_key(vk: int) -> None:
    _send_vk(vk, key_up=False)
    time.sleep(0.04)
    _send_vk(vk, key_up=True)


def _press_combo(*vks: int) -> None:
    for vk in vks:
        _send_vk(vk, key_up=False)
        time.sleep(0.03)
    for vk in reversed(vks):
        _send_vk(vk, key_up=True)
        time.sleep(0.03)


def _type_text(text: str, char_delay: float = 0.02) -> None:
    for ch in text:
        code = ord(ch)
        down = _INPUT(
            type=_INPUT_KEYBOARD,
            union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=_KEYEVENTF_UNICODE)),
        )
        up = _INPUT(
            type=_INPUT_KEYBOARD,
            union=_INPUT_UNION(
                ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP)
            ),
        )
        ctypes.windll.user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(_INPUT))
        ctypes.windll.user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_INPUT))
        if char_delay > 0:
            time.sleep(char_delay)


def _list_windows_by_class(class_name: str) -> set[int]:
    """Enumerate visible top-level HWNDs matching a Win32 window class."""
    user32 = ctypes.windll.user32
    found: set[int] = set()
    enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, buf, 128)
            if buf.value == class_name:
                found.add(int(hwnd))
        return True

    user32.EnumWindows(enum_proc_type(_cb), 0)
    return found


def _wait_for_new_window(class_name: str, existing: set[int], timeout_sec: float = 5.0) -> int:
    """Wait for a newly created visible window of class_name to appear."""
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        current = _list_windows_by_class(class_name)
        new_hwnds = current - existing
        if new_hwnds:
            return next(iter(new_hwnds))
        time.sleep(0.15)
    return 0


def _prepare_window(hwnd: int, x: int, y: int, width: int, height: int) -> None:
    """Restore, resize, and bring a window to foreground for clean unclipped capture."""
    if not hwnd:
        return
    user32 = ctypes.windll.user32
    user32.ShowWindow(ctypes.wintypes.HWND(hwnd), _SW_RESTORE)
    user32.MoveWindow(ctypes.wintypes.HWND(hwnd), x, y, width, height, True)
    user32.SetForegroundWindow(ctypes.wintypes.HWND(hwnd))
    time.sleep(0.8)


def _close_hwnd(hwnd: int) -> None:
    if hwnd:
        ctypes.windll.user32.PostMessageW(ctypes.wintypes.HWND(hwnd), _WM_CLOSE, 0, 0)


def collect_batch1(output_dir: Path = Path("data/raw")) -> dict[str, int]:
    """Collect Batch 1 multi-state Windows 10 training samples safely."""
    if sys.platform != "win32":
        raise RuntimeError("Batch 1 Windows collector requires Windows.")

    enable_dpi_awareness()
    output_dir = Path(output_dir)
    counts: dict[str, int] = {}

    # 1. Desktop & Taskbar (minimize all windows including terminal so icons are unoccluded)
    print("[1/4] Harvesting Windows Desktop & Taskbar (minimizing open windows briefly)...")
    desktop_samples = harvest_window(
        target="desktop",
        output_dir=output_dir,
        full_screen=True,
        max_depth=10,
        max_elements=120,
        minimize_others=True,
        settle_sec=0.9,
    )
    counts["desktop_and_taskbar"] = len(desktop_samples)
    print(f"      -> {len(desktop_samples)} controls captured.")

    # 2. Windows Search (minimize background + allow 2.6s for SearchApp tiles to render)
    print("[2/4] Harvesting Windows Search states...")
    search_total = 0
    minimize_all_windows()
    try:
        time.sleep(0.7)
        _press_combo(_VK_LWIN, ord("S"))
        time.sleep(2.6)
        search_total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=12,
                max_elements=60,
            )
        )
        for query in ("notepad", "file explorer", "settings"):
            _press_combo(_VK_CONTROL, ord("A"))
            time.sleep(0.06)
            _type_text(query)
            time.sleep(1.3)
            search_total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=12,
                    max_elements=60,
                )
            )
        _press_key(_VK_ESCAPE)
        time.sleep(0.25)
        _press_key(_VK_ESCAPE)
    finally:
        restore_all_windows()
        time.sleep(0.6)
    counts["windows_search"] = search_total
    print(f"      -> {search_total} controls captured.")

    # 3. File Explorer (wait for new CabinetWClass HWND, resize cleanly, paint before capture)
    print("[3/4] Harvesting File Explorer states...")
    explorer_total = 0
    existing_explorer = _list_windows_by_class("CabinetWClass")
    subprocess.Popen(["explorer.exe"])
    explorer_hwnd = _wait_for_new_window("CabinetWClass", existing_explorer, timeout_sec=5.0)
    try:
        _prepare_window(explorer_hwnd, 60, 25, 1040, 650)
        time.sleep(0.7)
        explorer_total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=10,
                max_elements=80,
            )
        )
        # Navigate to Desktop view inside Explorer
        _press_combo(_VK_MENU, ord("D"))
        time.sleep(0.25)
        _type_text("shell:Desktop")
        _press_key(_VK_RETURN)
        time.sleep(1.3)
        explorer_total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=10,
                max_elements=80,
            )
        )
    finally:
        if explorer_hwnd:
            _close_hwnd(explorer_hwnd)
            time.sleep(0.5)
    counts["file_explorer"] = explorer_total
    print(f"      -> {explorer_total} controls captured.")

    # 4. Notepad (main window + File menu + Edit menu + Save As via Alt+F -> A)
    print("[4/4] Harvesting Notepad states...")
    notepad_total = 0
    existing_notepad = _list_windows_by_class("Notepad")
    proc = subprocess.Popen(["notepad.exe"])
    notepad_hwnd = _wait_for_new_window("Notepad", existing_notepad, timeout_sec=5.0)
    try:
        _prepare_window(notepad_hwnd, 120, 50, 840, 540)
        notepad_total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=8,
                max_elements=60,
            )
        )
        # Type sample text so Edit menu items (Undo, Find, Select All) are enabled
        _type_text("Sky High test note", char_delay=0.01)
        time.sleep(0.2)

        # Open File menu
        _press_combo(_VK_MENU, ord("F"))
        time.sleep(0.7)
        notepad_total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=8,
                max_elements=60,
            )
        )
        _press_key(_VK_ESCAPE)
        time.sleep(0.3)

        # Open Edit menu
        _press_combo(_VK_MENU, ord("E"))
        time.sleep(0.7)
        notepad_total += len(
            harvest_window(
                target="foreground",
                output_dir=output_dir,
                full_screen=False,
                max_depth=8,
                max_elements=60,
            )
        )
        _press_key(_VK_ESCAPE)
        time.sleep(0.3)

        # Open Save As dialog via Ctrl+S (always opens Save As on Untitled Notepad)
        _press_combo(_VK_CONTROL, ord("S"))
        time.sleep(1.1)
        fg = get_foreground_window_info()
        if fg is not None and "save as" in fg.title.lower():
            notepad_total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=10,
                    max_elements=70,
                )
            )
        _press_key(_VK_ESCAPE)
        time.sleep(0.3)
    finally:
        if notepad_hwnd:
            _close_hwnd(notepad_hwnd)
            time.sleep(0.4)
            # Dismiss "Do you want to save changes?" prompt via Alt+N (Don't Save)
            fg_close = get_foreground_window_info()
            if fg_close is not None and fg_close.title.strip() == "Notepad":
                _press_combo(_VK_MENU, ord("N"))
                time.sleep(0.3)
        if proc.poll() is None:
            proc.terminate()
    counts["notepad"] = notepad_total
    print(f"      -> {notepad_total} controls captured.")
    return counts


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Sky High Batch 1 dataset on Windows 10.")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    args = parser.parse_args(list(argv) if argv is not None else None)

    summary = collect_batch1(output_dir=args.output_dir)
    print(f"Batch 1 collection complete: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
