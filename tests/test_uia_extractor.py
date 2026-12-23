"""Unit tests for UIA subtree traversal, filtering, and deduplication."""

from __future__ import annotations

from dataclasses import dataclass, field

from sky_high.dataset.schema import BoundingBox
from sky_high.dataset.uia_harvester import extract_uia_controls


@dataclass
class _Rect:
    left: int
    top: int
    right: int
    bottom: int


@dataclass
class _MockControl:
    ControlTypeName: str
    Name: str
    AutomationId: str = ""
    IsEnabled: bool = True
    IsOffscreen: bool = False
    BoundingRectangle: _Rect | None = None
    children: list["_MockControl"] = field(default_factory=list)

    def GetChildren(self) -> list["_MockControl"]:
        return self.children


def test_extract_uia_controls_filters_and_deduplicates() -> None:
    root = _MockControl(
        ControlTypeName="WindowControl",
        Name="Notepad",
        BoundingRectangle=_Rect(100, 100, 900, 700),
        children=[
            _MockControl(
                ControlTypeName="MenuItemControl",
                Name="File",
                BoundingRectangle=_Rect(110, 130, 150, 155),
            ),
            # Exact duplicate should be removed
            _MockControl(
                ControlTypeName="MenuItemControl",
                Name="File",
                BoundingRectangle=_Rect(110, 130, 150, 155),
            ),
            # Offscreen control should be skipped
            _MockControl(
                ControlTypeName="ButtonControl",
                Name="Hidden",
                IsOffscreen=True,
                BoundingRectangle=_Rect(200, 200, 260, 230),
            ),
            # Disabled control should be skipped
            _MockControl(
                ControlTypeName="ButtonControl",
                Name="DisabledBtn",
                IsEnabled=False,
                BoundingRectangle=_Rect(200, 200, 260, 230),
            ),
            # Valid AutomationId-only EditControl
            _MockControl(
                ControlTypeName="EditControl",
                Name="",
                AutomationId="SearchBox",
                BoundingRectangle=_Rect(300, 140, 500, 175),
            ),
        ],
    )

    cap_box = BoundingBox(left=100, top=100, right=900, bottom=700)
    controls = extract_uia_controls(root, capture_bbox=cap_box, max_depth=4)

    assert len(controls) == 2
    assert controls[0]["control_name"] == "File"
    assert controls[0]["bbox"] == BoundingBox(left=10, top=30, right=50, bottom=55)
    assert controls[1]["control_name"] == "SearchBox"
    assert controls[1]["bbox"] == BoundingBox(left=200, top=40, right=400, bottom=75)


def test_extract_uia_controls_skips_full_window_button_and_box_duplicates() -> None:
    root = _MockControl(
        ControlTypeName="WindowControl",
        Name="App",
        BoundingRectangle=_Rect(0, 0, 1000, 800),
        children=[
            # Huge 98% wrapper button should be skipped (non-EditControl)
            _MockControl(
                ControlTypeName="ButtonControl",
                Name="Wrapper",
                BoundingRectangle=_Rect(0, 0, 995, 795),
            ),
            # Legitimate full-area EditControl (e.g., Notepad editor) should be kept
            _MockControl(
                ControlTypeName="EditControl",
                Name="Text Editor",
                BoundingRectangle=_Rect(0, 40, 1000, 800),
            ),
            # Two different labels at exact same bbox -> only first kept
            _MockControl(
                ControlTypeName="ButtonControl",
                Name="Save",
                BoundingRectangle=_Rect(20, 10, 80, 35),
            ),
            _MockControl(
                ControlTypeName="MenuItemControl",
                Name="Save Wrapper",
                BoundingRectangle=_Rect(20, 10, 80, 35),
            ),
        ],
    )
    cap_box = BoundingBox(left=0, top=0, right=1000, bottom=800)
    controls = extract_uia_controls(root, capture_bbox=cap_box, max_depth=4)
    names = [c["control_name"] for c in controls]
    assert names == ["Text Editor", "Save"]


def test_extract_uia_controls_uses_bfs_so_shallow_buttons_precede_deep_lists() -> None:
    deep_items = [
        _MockControl(
            ControlTypeName="ListItemControl",
            Name=f"Row {i}",
            BoundingRectangle=_Rect(20, 60 + i * 25, 300, 80 + i * 25),
        )
        for i in range(10)
    ]
    root = _MockControl(
        ControlTypeName="WindowControl",
        Name="Save As",
        BoundingRectangle=_Rect(0, 0, 800, 600),
        children=[
            _MockControl(
                ControlTypeName="PaneControl",
                Name="FileList",
                BoundingRectangle=_Rect(10, 50, 700, 500),
                children=deep_items,
            ),
            _MockControl(
                ControlTypeName="ButtonControl",
                Name="Save",
                BoundingRectangle=_Rect(600, 540, 680, 575),
            ),
            _MockControl(
                ControlTypeName="ButtonControl",
                Name="Cancel",
                BoundingRectangle=_Rect(700, 540, 780, 575),
            ),
        ],
    )
    cap_box = BoundingBox(left=0, top=0, right=800, bottom=600)
    controls = extract_uia_controls(root, capture_bbox=cap_box, max_depth=4, max_elements=5)
    names = [c["control_name"] for c in controls]
    assert "Save" in names
    assert "Cancel" in names


def test_extract_uia_controls_strips_invisible_unicode_joiners() -> None:
    root = _MockControl(
        ControlTypeName="WindowControl",
        Name="Search",
        BoundingRectangle=_Rect(0, 0, 800, 600),
        children=[
            _MockControl(
                ControlTypeName="ListItemControl",
                Name="settings\u2060 windows\u200b",
                BoundingRectangle=_Rect(20, 40, 220, 80),
            ),
        ],
    )
    cap_box = BoundingBox(left=0, top=0, right=800, bottom=600)
    controls = extract_uia_controls(root, capture_bbox=cap_box, max_depth=4)
    assert len(controls) == 1
    assert controls[0]["control_name"] == "settings windows"
