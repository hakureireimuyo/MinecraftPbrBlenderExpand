"""RNA properties, palettes, operators, panel layouts, and standalone Workbench editor."""
from __future__ import annotations

from . import operators, palette, panels, props, workbench


def register() -> None:
    props.register()
    palette.register()
    operators.register()
    workbench.register()


def unregister() -> None:
    workbench.unregister()
    operators.unregister()
    palette.unregister()
    props.unregister()


__all__ = [
    "operators",
    "palette",
    "panels",
    "props",
    "workbench",
    "register",
    "unregister",
]
