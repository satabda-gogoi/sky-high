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
    "ButtonControl": ("Click the '{name}' button", "Press '{name}'", "Activate the '{name}' button"),
    "MenuItemControl": ("Click the '{name}' menu item", "Open '{name}' in the menu", "Select '{name}'"),
    "EditControl": ("Focus the '{name}' input field", "Click inside '{name}'", "Select the '{name}' text box"),
    "ListItemControl": ("Select '{name}' from the list", "Click '{name}'", "Open '{name}'"),
    "TabItemControl": ("Switch to the '{name}' tab", "Click the '{name}' tab"),
    "TreeItemControl": ("Select '{name}' in the navigation tree", "Click '{name}'"),
    "CheckBoxControl": ("Toggle the '{name}' checkbox", "Click '{name}'"),
    "RadioButtonControl": ("Select the '{name}' option", "Click '{name}'"),
    "ComboBoxControl": ("Open the '{name}' dropdown", "Click '{name}'"),
    "HyperlinkControl": ("Click the '{name}' link", "Open '{name}'"),
    "SplitButtonControl": ("Click the '{name}' split button", "Select '{name}'"),
}

_FRIENDLY_APP_NAMES: dict[str, str] = {
    "notepad.exe": "Notepad",
    "explorer.exe": "File Explorer",
    "searchhost.exe": "Windows Search",
    "searchapp.exe": "Windows Search",
    "startmenuexperiencehost.exe": "Start Menu",
}


def friendly_app_name(app_name: str) -> str:
    """Map Windows executable names to clean display names."""
    key = app_name.strip().lower()
    if key in _FRIENDLY_APP_NAMES:
        return _FRIENDLY_APP_NAMES[key]
    return app_name.removesuffix(".exe").strip()


def build_prompt(
    control_name: str,
    control_type: str = "",
    app_name: str = "",
    sample_id: str = "",
) -> str:
    """Build a deterministic, varied grounding prompt with strict coordinate-only instruction."""
    clean_name = " ".join(control_name.split())
    templates: Sequence[str] = _TYPE_VERBS.get(
        control_type,
        ("Click '{name}'", "Select '{name}'", "Target '{name}'"),
    )
    digest = int(hashlib.sha256(f"{sample_id}:{clean_name}".encode("utf-8")).hexdigest(), 16)
    action = templates[digest % len(templates)].format(name=clean_name)

    app_label = friendly_app_name(app_name)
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
