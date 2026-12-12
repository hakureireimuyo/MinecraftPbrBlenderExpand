"""MC PBR Texture Set Manager.

One shared preview studio, many independent texture sets. Each set owns eight
separate authoring images (albedo, normal, height, AO, roughness, metallic, F0,
emissive) and a preview material. LabPBR packing happens only on export.
"""
import traceback

import bpy

from . import core, props, relief, ui
from .studio import upgrade_stack_layout

bl_info = {
    "name": "MC PBR Texture Set Manager",
    "author": "Claude + user",
    "version": (1, 9, 0),
    "blender": (5, 1, 0),
    "location": "View3D > Sidebar > MC PBR",
    "description": "Manage Minecraft PBR texture sets and blocks; paint independent channels and pack on export",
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
    upgrade_stack_layout(scene)
    core.ensure_current_set(scene)
    core.apply_active_set(scene)
    return True


def _auto_setup_timer():
    try:
        _auto_setup()
    except Exception:
        traceback.print_exc()
    return None  # run once


def register():
    props.register()
    ui.register()
    core.register_handlers()
    relief.register()

    # Enabling an add-on can happen inside a restricted context where
    # bpy.context.scene is unavailable. Try data scenes first; if even that is
    # not ready, defer one setup pass to a timer. Never make enabling fatal.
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
