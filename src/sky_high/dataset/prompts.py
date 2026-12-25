"""Prompt generation for coordinate-only GUI grounding datasets."""

from __future__ import annotations

import hashlib
import os
from typing import Sequence

SYSTEM_INSTRUCTION = (
    "You are a fast Windows GUI coordinate grounder. "
    "Return only normalized [0-1000] JSON coordinates for the requested UI element."
)

_TYPE_VERBS: dict[str, tuple[str, ...]] = {
    "ButtonControl": (
        "Click the '{name}' button",
        "Press '{name}'",
        "Activate the '{name}' button",
        "Click on '{name}'",
    ),
    "MenuItemControl": ("Click the '{name}' menu item", "Open '{name}' in the menu", "Select '{name}'"),
    "EditControl": ("Focus the '{name}' input field", "Click inside '{name}'", "Select the '{name}' text box"),
    "ListItemControl": ("Select '{name}' from the list", "Click '{name}'", "Open '{name}'"),
    "TabItemControl": ("Switch to the '{name}' tab", "Click the '{name}' tab"),
    "TreeItemControl": ("Select '{name}' in the navigation tree", "Open '{name}' in the tree"),
    "CheckBoxControl": ("Toggle the '{name}' checkbox", "Check '{name}'", "Click '{name}'"),
    "RadioButtonControl": ("Select the '{name}' option", "Choose '{name}'"),
    "ComboBoxControl": ("Open the '{name}' dropdown", "Select '{name}' dropdown"),
    "HyperlinkControl": ("Click the '{name}' link", "Open '{name}' link", "Click on '{name}'"),
    "SplitButtonControl": ("Click the '{name}' split button", "Select '{name}'"),
    "DataItemControl": ("Select '{name}' in the table", "Click '{name}'"),
    "SliderControl": ("Click the '{name}' slider", "Adjust '{name}'"),
}

_FRIENDLY_APP_NAMES: dict[str, str] = {
    "notepad.exe": "Notepad",
    "explorer.exe": "File Explorer",
    "searchhost.exe": "Windows Search",
    "searchapp.exe": "Windows Search",
    "startmenuexperiencehost.exe": "Start Menu",
    "msedge.exe": "Microsoft Edge",
    "chrome.exe": "Google Chrome",
    "opera.exe": "Opera GX",
    "code.exe": "VS Code",
    "applicationframehost.exe": "Calculator",
    "calculatorapp.exe": "Calculator",
    "calculator.exe": "Calculator",
    "systemsettings.exe": "Windows Settings",
    "taskmgr.exe": "Task Manager",
    "control.exe": "Control Panel",
    "powershell.exe": "Windows PowerShell",
    "windowsterminal.exe": "Windows Terminal",
    "cmd.exe": "Command Prompt",
}


def friendly_app_name(app_name: str, window_title: str = "") -> str:
    """Map Windows executable names and window titles to clean display names."""
    key = app_name.strip().lower()
    title_l = window_title.strip().lower()
    if key == "applicationframehost.exe":
        if "settings" in title_l:
            return "Windows Settings"
        if "calculator" in title_l:
            return "Calculator"
        return ""
    if key == "explorer.exe":
        if "taskbar" in title_l:
            return "Windows Taskbar"
        if any(tok in title_l for tok in ("control panel", "programs and features", "ease of access")):
            return "Control Panel"
        if title_l.startswith("desktop"):
            return "Windows Desktop"
        return "File Explorer"
    if key in _FRIENDLY_APP_NAMES:
        return _FRIENDLY_APP_NAMES[key]
    return app_name.removesuffix(".exe").strip()


_ICON_BUTTON_NAMES = frozenset(
    {
        "archive",
        "back",
        "bookmark",
        "compose",
        "delete",
        "download",
        "extensions menu",
        "filter",
        "forward",
        "fullscreen",
        "like",
        "mute",
        "notifications",
        "play",
        "refresh",
        "reload",
        "search",
        "settings",
        "share",
        "sidebar setup",
        "star",
    }
)


def _format_taskbar_or_icon_action(clean_name: str, control_type: str, digest: int, window_title: str) -> str | None:
    """Return natural icon/taskbar phrasings for a fraction of taskbar and icon-only controls."""
    lower = clean_name.lower()
    if "taskbar" in window_title.lower() and " - " in clean_name and "running window" in lower:
        app_short = clean_name.split(" - ", 1)[0].strip()
        if app_short and digest % 3 == 0:
            variants = (
                f"Click the '{app_short}' taskbar icon",
                f"Open '{app_short}' from the taskbar",
                f"Switch to '{app_short}' on the taskbar",
            )
            return variants[(digest >> 4) % len(variants)]
    if control_type == "ButtonControl" and lower in _ICON_BUTTON_NAMES and digest % 3 == 1:
        variants = (
            f"Click the '{clean_name}' icon",
            f"Tap the {lower} icon",
        )
        return variants[(digest >> 4) % len(variants)]
    return None


def build_prompt(
    control_name: str,
    control_type: str = "",
    app_name: str = "",
    sample_id: str = "",
    window_title: str = "",
) -> str:
    """Build a deterministic, varied grounding prompt with strict coordinate-only instruction."""
    clean_name = " ".join(control_name.split())
    templates: Sequence[str] = _TYPE_VERBS.get(
        control_type,
        ("Click '{name}'", "Select '{name}'", "Target '{name}'"),
    )
    digest = int(hashlib.sha256(f"{sample_id}:{clean_name}".encode("utf-8")).hexdigest(), 16)
    action = _format_taskbar_or_icon_action(clean_name, control_type, digest, window_title)
    if action is None:
        action = templates[digest % len(templates)].format(name=clean_name)

    app_label = friendly_app_name(app_name, window_title=window_title)
    if app_label and digest % 2 == 0:
        action = f"{action} in {app_label}"

    return f"Target: {action}. Return only normalized [0-1000] JSON coordinates."


def paraphrase_with_gemini(prompts: Sequence[str], model: str = "gemini-2.5-flash-lite") -> list[str]:
    """Optional low-cost prompt paraphrasing via Google Gemini Flash-Lite API."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    from google import genai  # type: ignore[import-not-found]

    client = genai.Client(api_key=api_key)
    paraphrased: list[str] = []
    for prompt in prompts:
        resp = client.models.generate_content(
            model=model,
            contents=(
                "Rewrite this short Windows UI click instruction naturally in 5-10 words "
                "without changing the exact quoted element name. Return only the rewritten line.\n\n"
                f"{prompt}"
            ),
        )
        text = (resp.text or "").strip()
        if text:
            paraphrased.append(f"{text} Return only normalized [0-1000] JSON coordinates.")
        else:
            paraphrased.append(prompt)
    return paraphrased
