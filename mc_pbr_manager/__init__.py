"""MC PBR Model and Texture Manager.

Pure in-memory painting backed by two isomorphic SQLite databases:
- `library.sqlite` (`mc_pbr_library_db`): owns all work-in-progress, unassigned,
  and finished material binary channel blobs plus color swatch history.
- `materials.sqlite` (`mc_pbr_game_db`): owns the official game block roster
  (`minecraft roster`) and receives atomically published face bindings + raw
  binary material channels for direct runtime loading without PNG transcoding.
"""
from __future__ import annotations

import traceback

bl_info = {
    "name": "MC PBR Model and Texture Manager",
    "author": "siwei",
    "version": (4, 0, 0),
    "blender": (5, 1, 0),
    "location": "3D View > Sidebar > MC PBR 或 Window > MC PBR 工作台",
    "description": "Blender-native block models, instances, editable shapes, bound lights and nine-channel PBR painting",
    "category": "Material",
}

try:
    import bpy  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover - allows importing pure-Python subpackages in CLI/tests
    bpy = None


def _active_scene():
    if bpy is None:
        return None
    try:
        scene = getattr(bpy.context, "scene", None)
    except Exception:
        scene = None
    if scene is not None:
        return scene
    try:
        if len(bpy.data.scenes) > 0:
            return bpy.data.scenes[0]
    except Exception:
        pass
    return None


def _auto_setup() -> bool:
    from . import core

    scene = _active_scene()
    if scene is None:
        return False
    core.setup_scene(scene)
    return True


def _auto_setup_timer():
    try:
        _auto_setup()
    except Exception:
        traceback.print_exc()
    return None


def register():
    if bpy is None:
        raise RuntimeError("MC PBR Texture Set Manager must be registered inside Blender")
    from . import core, ui
    from .studio import relief

    ui.register()
    core.register_handlers()
    relief.register()

    try:
        if not _auto_setup():
            bpy.app.timers.register(_auto_setup_timer, first_interval=0.25)
    except Exception:
        traceback.print_exc()


def unregister():
    if bpy is None:
        return
    from . import core, ui
    from .studio import relief

    relief.unregister()
    core.unregister_handlers()
    ui.unregister()


if __name__ == "__main__" and bpy is not None:
    register()
