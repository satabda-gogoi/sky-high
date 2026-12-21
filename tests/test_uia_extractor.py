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
