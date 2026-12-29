"""Blender file lifecycle hooks for SQLite persistence."""
from __future__ import annotations

import os
import traceback

import bpy

from ..domain import blocks
from ..domain.records import game_db_abs, upgrade_project_paths
from ..domain.texture_sets import clear_session, ensure_current_set, save_all_libraries
from ..studio import relief
from ..studio.preview import apply_active_set
from ..studio.stage import upgrade_stack_layout
from ..ui import models, palette

_HANDLERS_REGISTERED = False


def setup_scene(scene) -> None:
    upgrade_project_paths(scene)
    upgrade_stack_layout(scene)
    ensure_current_set(scene)
    palette.sync_used_color_icons(scene)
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
    clear_session()
    blocks.clear_session()
    relief.invalidate_caches()
    for scene in bpy.data.scenes:
        try:
            setup_scene(scene)
        except Exception:
            traceback.print_exc()
    try:
        # The saved object can differ from the material chosen in the paint list.
        models.follow_active(remember_only=True)
        relief.cleanup_unused_tiles()
    except Exception:
        traceback.print_exc()


@bpy.app.handlers.persistent
def _on_undo_or_redo(*args):
    try:
        relief.invalidate_caches()
        palette.reset_canvas_tracker()
    except Exception:
        traceback.print_exc()


def register_handlers():
    global _HANDLERS_REGISTERED
    if _HANDLERS_REGISTERED:
        return
    bpy.app.handlers.save_pre.append(_on_save_pre)
    bpy.app.handlers.load_post.append(_on_load_post)
    bpy.app.handlers.undo_post.append(_on_undo_or_redo)
    bpy.app.handlers.redo_post.append(_on_undo_or_redo)
    _HANDLERS_REGISTERED = True


def unregister_handlers():
    global _HANDLERS_REGISTERED
    clear_session()
    blocks.clear_session()
    for handlers, callback in (
        (bpy.app.handlers.save_pre, _on_save_pre),
        (bpy.app.handlers.load_post, _on_load_post),
        (bpy.app.handlers.undo_post, _on_undo_or_redo),
        (bpy.app.handlers.redo_post, _on_undo_or_redo),
    ):
        if callback in handlers:
            try:
                handlers.remove(callback)
            except ValueError:
                pass
    _HANDLERS_REGISTERED = False
