"""Blender file lifecycle hooks for SQLite persistence."""
import os
import traceback

import bpy

from . import blocks
from .preview import apply_active_set
from .records import game_db_abs, upgrade_project_paths
from .studio import upgrade_stack_layout
from .texture_sets import ensure_current_set, save_all_libraries


_HANDLERS_REGISTERED = False


def setup_scene(scene) -> None:
    upgrade_project_paths(scene)
    upgrade_stack_layout(scene)
    ensure_current_set(scene)
    if os.path.isfile(game_db_abs(scene)):
        blocks.load_roster(scene)
    apply_active_set(scene)


@bpy.app.handlers.persistent
def _on_save_pre(*args):
    try:
        save_all_libraries()
        for scene in bpy.data.scenes:
            blocks.save_draft_roster(scene)
    except Exception:
        traceback.print_exc()


@bpy.app.handlers.persistent
def _on_load_post(*args):
    for scene in bpy.data.scenes:
        try:
            setup_scene(scene)
        except Exception:
            traceback.print_exc()


def register_handlers():
    global _HANDLERS_REGISTERED
    if _HANDLERS_REGISTERED:
        return
    bpy.app.handlers.save_pre.append(_on_save_pre)
    bpy.app.handlers.load_post.append(_on_load_post)
    _HANDLERS_REGISTERED = True


def unregister_handlers():
    global _HANDLERS_REGISTERED
    for handlers, callback in (
        (bpy.app.handlers.save_pre, _on_save_pre),
        (bpy.app.handlers.load_post, _on_load_post),
    ):
        if callback in handlers:
            try:
                handlers.remove(callback)
            except ValueError:
                pass
    _HANDLERS_REGISTERED = False
