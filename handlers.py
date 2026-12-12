"""Blender file lifecycle hooks."""
import traceback

import bpy

from .images import save_all_sources
from .preview import apply_active_set
from .studio import upgrade_stack_layout
from .texture_sets import ensure_current_set


_HANDLERS_REGISTERED = False


@bpy.app.handlers.persistent
def _on_save_pre(*args):
    try:
        save_all_sources()
    except Exception:
        traceback.print_exc()


@bpy.app.handlers.persistent
def _on_load_post(*args):
    for scene in bpy.data.scenes:
        try:
            upgrade_stack_layout(scene)
            ensure_current_set(scene)
            apply_active_set(scene)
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
