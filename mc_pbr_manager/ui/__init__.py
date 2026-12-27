"""RNA properties, palettes, operators, panel layouts, and standalone Workbench editor."""
from __future__ import annotations


def register() -> None:
    from . import models, operators, palette, props, workbench

    props.register()
    palette.register()
    operators.register()
    models.register()
    workbench.register()


def unregister() -> None:
    from . import models, operators, palette, props, workbench

    workbench.unregister()
    models.unregister()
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
