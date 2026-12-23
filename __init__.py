"""MC PBR Texture Set Manager (v3.0 Dual-SQLite Architecture).

Pure in-memory painting backed by two isomorphic SQLite databases:
- `library.sqlite` (`mc_pbr_library_db`): owns all work-in-progress, unassigned,
  and finished material binary channel blobs.
- `materials.sqlite` (`mc_pbr_game_db`): owns the official game block roster
  (`minecraft roster`) and receives atomically published face bindings + raw
  binary material channels for direct runtime loading without PNG transcoding.
"""
import traceback

import bpy

from . import core, props, relief, ui

bl_info = {
    "name": "MC PBR Texture Set Manager",
    "author": "Claude + user",
    "version": (3, 0, 0),
    "blender": (5, 1, 0),
    "location": "View3D > Sidebar > MC PBR",
    "description": "Paint Minecraft PBR textures in memory and sync directly via SQLite binary databases",
    "category": "Material",
}


def _active_scene():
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


def _auto_setup():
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
    props.register()
    ui.register()
    core.register_handlers()
    relief.register()

    try:
        if not _auto_setup():
            bpy.app.timers.register(_auto_setup_timer, first_interval=0.25)
    except Exception:
        traceback.print_exc()


def unregister():
    relief.unregister()
    core.unregister_handlers()
    ui.unregister()
    props.unregister()


if __name__ == "__main__":
    register()
