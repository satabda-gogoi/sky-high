"""Targeted Batch 2.5 rebalance collector and privacy cleanup for Sky High (Windows 10)."""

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
from sky_high.dataset.schema import RawSample
from sky_high.dataset.uia_harvester import (
    harvest_window,
    minimize_all_windows,
    restore_all_windows,
)

_VK_PAGEDOWN = 0x22


def purge_sensitive_save_as_sessions(raw_dir: Path = Path("data/raw")) -> int:
    """Remove prior Save As captures that exposed local non-Desktop directory contents."""
    raw_dir = Path(raw_dir)
    records_path = raw_dir / "records.jsonl"
    if not records_path.exists():
        return 0

    rows = [
        RawSample.model_validate_json(line)
        for line in records_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    bad_sessions = {
        r.session_id
        for r in rows
        if r.app_name.lower() == "notepad.exe"
        and any(tok in r.control_name.lower() for tok in ("gemini.txt", "groq.txt", "hugging_face_tokens"))
    }
    if not bad_sessions:
        return 0

    kept: list[RawSample] = []
    removed_imgs: set[Path] = set()
    for r in rows:
        if r.session_id in bad_sessions:
            removed_imgs.add(raw_dir / r.image_path)
        else:
            kept.append(r)

    records_path.write_text(
        "\n".join(r.model_dump_json() for r in kept) + ("\n" if kept else ""),
        encoding="utf-8",
    )
    for img in removed_imgs:
        if img.exists():
            img.unlink()
    return len(bad_sessions)


def _collect_start_and_desktop(output_dir: Path) -> int:
    total = 0
    print("[1/3] Harvesting Desktop & Start Menu tiles...")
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
        time.sleep(1.5)
        for full_flag in (False, True):
            total += len(
                harvest_window(
                    target="start",
                    output_dir=output_dir,
                    full_screen=full_flag,
                    max_depth=10,
                    max_elements=100,
                )
            )
        _press_key(_VK_PAGEDOWN)
        time.sleep(0.6)
        total += len(
            harvest_window(
                target="start",
                output_dir=output_dir,
                full_screen=True,
                max_depth=10,
                max_elements=100,
            )
        )
        _press_key(_VK_ESCAPE)
        time.sleep(0.3)
    finally:
        restore_all_windows()
        time.sleep(0.5)
    print(f"      -> {total} controls captured.")
    return total


def _collect_desktop_with_open_app(output_dir: Path) -> int:
    """Capture Desktop icons alongside a non-occluding compact window on the right."""
    total = 0
    print("[2/3] Harvesting Desktop alongside compact floating Notepad window...")
    minimize_all_windows()
    existing_notepad = _list_windows_by_class("Notepad")
    proc = subprocess.Popen(["notepad.exe"])
    hwnd = _wait_for_new_window("Notepad", existing_notepad, timeout_sec=5.0)
    try:
        _prepare_window(hwnd, 680, 90, 560, 420)
        _type_text("Desktop + floating window context.", char_delay=0.01)
        time.sleep(0.3)
        total += len(
            harvest_window(
                target="desktop",
                output_dir=output_dir,
                full_screen=True,
                max_depth=10,
                max_elements=120,
            )
        )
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
        restore_all_windows()
        time.sleep(0.5)
    print(f"      -> {total} controls captured.")
    return total


def _collect_notepad_dialogs(output_dir: Path) -> int:
    total = 0
    print("[3/3] Harvesting Notepad dialogs (Find, Replace, Font, Save As -> Desktop)...")
    existing_notepad = _list_windows_by_class("Notepad")
    proc = subprocess.Popen(["notepad.exe"])
    hwnd = _wait_for_new_window("Notepad", existing_notepad, timeout_sec=5.0)
    try:
        _prepare_window(hwnd, 120, 60, 860, 560)
        _type_text("Sky High Batch 2.5 dialog training sample.", char_delay=0.01)
        time.sleep(0.2)

        # Find dialog via Edit -> Find (or Ctrl+F)
        existing_dlgs = _list_windows_by_class("#32770")
        _press_combo(_VK_CONTROL, ord("F"))
        find_hwnd = _wait_for_new_window("#32770", existing_dlgs, timeout_sec=3.0)
        if find_hwnd:
            ctypes.windll.user32.SetForegroundWindow(find_hwnd)
            time.sleep(0.5)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=10,
                    max_elements=60,
                )
            )
            _close_hwnd(find_hwnd)
            time.sleep(0.3)

        # Font dialog via Alt+O -> F
        existing_dlgs = _list_windows_by_class("#32770")
        _press_combo(_VK_MENU, ord("O"))
        time.sleep(0.4)
        _press_key(ord("F"))
        font_hwnd = _wait_for_new_window("#32770", existing_dlgs, timeout_sec=3.0)
        if font_hwnd:
            ctypes.windll.user32.SetForegroundWindow(font_hwnd)
            time.sleep(0.6)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=10,
                    max_elements=60,
                )
            )
            _close_hwnd(font_hwnd)
            time.sleep(0.3)

        # Save As dialog navigated safely to shell:Desktop
        existing_dlgs = _list_windows_by_class("#32770")
        _press_combo(_VK_CONTROL, ord("S"))
        save_hwnd = _wait_for_new_window("#32770", existing_dlgs, timeout_sec=3.0)
        if save_hwnd:
            ctypes.windll.user32.SetForegroundWindow(save_hwnd)
            time.sleep(0.5)
            _press_combo(_VK_MENU, ord("D"))
            time.sleep(0.2)
            _type_text("shell:Desktop", char_delay=0.01)
            _press_key(_VK_RETURN)
            time.sleep(0.9)
            total += len(
                harvest_window(
                    target="foreground",
                    output_dir=output_dir,
                    full_screen=False,
                    max_depth=10,
                    max_elements=100,
                )
            )
            _close_hwnd(save_hwnd)
            time.sleep(0.3)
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


def collect_batch2_5(output_dir: Path = Path("data/raw")) -> dict[str, int]:
    """Purge leaked Save As session and collect balanced Batch 2.5 Windows 10 states."""
    if sys.platform != "win32":
        raise RuntimeError("Batch 2.5 collector requires Windows.")

    enable_dpi_awareness()
    output_dir = Path(output_dir)
    purged = purge_sensitive_save_as_sessions(output_dir)
    if purged:
        print(f"Removed {purged} prior Save As session(s) containing non-Desktop directory items.")

    return {
        "purged_sessions": purged,
        "start_and_desktop": _collect_start_and_desktop(output_dir),
        "desktop_with_window": _collect_desktop_with_open_app(output_dir),
        "notepad_dialogs": _collect_notepad_dialogs(output_dir),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Sky High Batch 2.5 rebalance dataset.")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    args = parser.parse_args(list(argv) if argv is not None else None)

    summary = collect_batch2_5(output_dir=args.output_dir)
    print(f"Batch 2.5 collection complete: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
