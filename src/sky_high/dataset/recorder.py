"""Interactive pre-click Windows demonstration recorder with UIA auto-labeling."""

from __future__ import annotations

import argparse
import queue
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from PIL import Image

from sky_high.capture import (
    ScreenCapture,
    capture_screen,
    crop_to_bbox,
    enable_dpi_awareness,
    get_foreground_window_info,
    remap_bbox_to_crop,
)
from sky_high.dataset.schema import BoundingBox, RawSample


class PreClickBuffer:
    """Maintains the latest pre-click screenshot so fast clicks capture UI before transitions."""

    def __init__(self, interval_sec: float = 0.12, crop_foreground: bool = True) -> None:
        self.interval_sec = interval_sec
        self.crop_foreground = crop_foreground
        self._lock = threading.Lock()
        self._latest: tuple[ScreenCapture, object] | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def snapshot(self) -> tuple[ScreenCapture, object] | None:
        with self._lock:
            return self._latest

    def _run(self) -> None:
        enable_dpi_awareness()
        while not self._stop_event.is_set():
            try:
                fg = get_foreground_window_info() if self.crop_foreground else None
                cap = capture_screen(region=fg.bbox if fg is not None else None)
                with self._lock:
                    self._latest = (cap, fg)
            except Exception:
                pass
            self._stop_event.wait(self.interval_sec)


class DemonstrationRecorder:
    """Records human mouse clicks paired with pre-click frames and Windows UIA metadata."""

    def __init__(
        self,
        output_dir: Path = Path("data/raw"),
        crop_foreground: bool = True,
        interval_sec: float = 0.12,
    ) -> None:
        if sys.platform != "win32":
            raise RuntimeError("DemonstrationRecorder requires Windows.")
        self.output_dir = Path(output_dir)
        self.images_dir = self.output_dir / "images"
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.records_path = self.output_dir / "records.jsonl"
        self.crop_foreground = crop_foreground
        self.session_id = f"rec_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
        self._buffer = PreClickBuffer(interval_sec=interval_sec, crop_foreground=crop_foreground)
        self._queue: queue.Queue[tuple[int, int, ScreenCapture, object] | None] = queue.Queue()
        self._paused = False
        self._stop_event = threading.Event()
        self._count = 0

    def _worker(self) -> None:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            with self.records_path.open("a", encoding="utf-8") as fh:
                while True:
                    item = self._queue.get()
                    if item is None:
                        break
                    x, y, cap, fg = item
                    try:
                        ctrl = auto.ControlFromPoint(x, y)
                        name = (getattr(ctrl, "Name", "") or "").strip()
                        ctrl_type = getattr(ctrl, "ControlTypeName", "") or ""
                        auto_id = (getattr(ctrl, "AutomationId", "") or "").strip()
                        rect = getattr(ctrl, "BoundingRectangle", None)
                    except Exception:
                        continue

                    if not (name or auto_id) or rect is None:
                        continue

                    try:
                        abs_box = BoundingBox(
                            left=int(rect.left),
                            top=int(rect.top),
                            right=int(rect.right),
                            bottom=int(rect.bottom),
                        )
                    except ValueError:
                        continue

                    cap_box = BoundingBox(
                        left=cap.origin_x,
                        top=cap.origin_y,
                        right=cap.origin_x + cap.width,
                        bottom=cap.origin_y + cap.height,
                    )
                    local_box = remap_bbox_to_crop(abs_box, cap_box)
                    if local_box is None or local_box.width < 4 or local_box.height < 4:
                        continue

                    local_x = max(0, min(cap.width - 1, x - cap.origin_x))
                    local_y = max(0, min(cap.height - 1, y - cap.origin_y))

                    sample_id = f"{self.session_id}_{self._count:04d}"
                    rel_img = f"images/{sample_id}.png"
                    cap.image.save(self.output_dir / rel_img, format="PNG")

                    sample = RawSample(
                        sample_id=sample_id,
                        session_id=self.session_id,
                        timestamp_utc=datetime.now(timezone.utc).isoformat(),
                        source_mode="recorder",
                        image_path=rel_img,
                        image_width=cap.width,
                        image_height=cap.height,
                        origin_x=cap.origin_x,
                        origin_y=cap.origin_y,
                        dpi_scale=fg.dpi_scale if fg is not None else 1.0,
                        app_name=fg.app_name if fg is not None else "",
                        window_title=fg.title if fg is not None else "",
                        window_bbox=fg.bbox if fg is not None else None,
                        control_name=name or auto_id,
                        control_type=ctrl_type,
                        automation_id=auto_id,
                        bbox=local_box,
                        click_point=(local_x, local_y),
                    )
                    fh.write(sample.model_dump_json() + "\n")
                    fh.flush()
                    self._count += 1
                    print(f"[{self._count}] {sample.app_name} | {sample.control_type} '{sample.control_name}' -> ({local_x}, {local_y})")

    def run(self) -> int:
        from pynput import keyboard, mouse

        enable_dpi_awareness()
        self._buffer.start()
        worker = threading.Thread(target=self._worker, daemon=True)
        worker.start()

        def on_click(x: int, y: int, button: object, pressed: bool) -> None:
            if not pressed or self._paused or self._stop_event.is_set():
                return
            if str(button) != "Button.left":
                return
            snap = self._buffer.snapshot()
            if snap is None:
                fg = get_foreground_window_info() if self.crop_foreground else None
                cap = capture_screen(region=fg.bbox if fg is not None else None)
            else:
                cap, fg = snap
            self._queue.put((int(x), int(y), cap, fg))

        def on_press(key: object) -> bool | None:
            if key == keyboard.Key.f9:
                self._paused = not self._paused
                print("Recorder PAUSED" if self._paused else "Recorder RESUMED")
            elif key == keyboard.Key.f10:
                print("Stopping recorder (F10 pressed)...")
                self._stop_event.set()
                return False
            return None

        print("Sky High Recorder active. Left-click to capture samples | F9: Pause/Resume | F10: Stop.")
        with mouse.Listener(on_click=on_click) as m_listener, keyboard.Listener(on_press=on_press) as k_listener:
            while not self._stop_event.is_set():
                time.sleep(0.1)
            m_listener.stop()
            k_listener.stop()

        self._buffer.stop()
        self._queue.put(None)
        worker.join(timeout=5.0)
        print(f"Saved {self._count} recorded samples to {self.records_path}")
        return self._count


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record interactive Windows clicks with UIA auto-labels.")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--full-screen", action="store_true", help="Record full monitor instead of active window crop.")
    parser.add_argument("--interval", type=float, default=0.12, help="Pre-click buffer refresh interval (seconds).")
    args = parser.parse_args(list(argv) if argv is not None else None)

    recorder = DemonstrationRecorder(
        output_dir=args.output_dir,
        crop_foreground=not args.full_screen,
        interval_sec=args.interval,
    )
    recorder.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
