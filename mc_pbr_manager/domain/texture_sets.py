"""SQLite-backed texture set asset library lifecycle and pure in-memory painting management."""
from __future__ import annotations

import hashlib
import os
import traceback

import bpy
import numpy as np

from ..storage import db
from ..storage.images import (
    channel_array,
    create_or_update_memory_image,
    is_set_dirty,
    mark_scene_images_clean,
    mark_set_images_clean,
    normal_from_height,
    read_pixels,
    resize_nearest,
    write_pixels,
)
from ..studio.materials import build_set_material
from ..studio.preview import apply_active_set, apply_block_preview, apply_channel
from ..ui import palette
from . import channels
from .records import (
    active_set,
    can_enable_opacity_on_set,
    channel_enabled,
    game_db_abs,
    library_db_abs,
    safe_filename,
    same_struct,
    unique_set_name,
)

_SUPPRESS_CALLBACKS = False
_BASELINES = {}
_LOADED_LIBRARIES = {}


def clear_session():
    _BASELINES.clear()
    _LOADED_LIBRARIES.clear()


def _signature(record):
    # Compare canonical encoded bytes, including toggles, without retaining another copy of the images.
    return hashlib.blake2s(repr(record).encode()).digest()


def _baseline(scene):
    return _BASELINES.setdefault((scene.session_uid, library_db_abs(scene)), {})


def publish_mesh_materials(scene, names):
    if names:
        save_library(scene)
        db.publish_mesh_materials(library_db_abs(scene), game_db_abs(scene), names)


def is_suppressing_callbacks() -> bool:
    return _SUPPRESS_CALLBACKS


def _serialize_item_for_db(item) -> dict:
    size = max(8, int(item.resolution or 32))
    mask = db.mask_from_set(item)
    enabled = db.enabled_keys_from_mask(mask)
    arrays = {}
    for key in channels.CHANNEL_KEYS:
        if key not in enabled:
            arrays[key] = None
            continue
        img = getattr(item, key, None)
        pix = read_pixels(img) if img is not None else None
        arrays[key] = resize_nearest(pix, size) if pix is not None else channels.default_array(key, size)
    return {
        "name": item.name,
        "resolution": size,
        "normal_mode": item.normal_mode if item.normal_mode in {"HEIGHT", "IMAGE"} else "HEIGHT",
        "normal_strength": 1.0,
        "enabled_mask": mask,
        "channels": db.encode_authoring_channels(size, enabled, arrays),
    }


def save_library(scene) -> int:
    """Persist only edits made since this scene loaded or last saved the library."""
    if scene is None:
        return 0
    lib_path = library_db_abs(scene)
    used_colors = palette.scene_used_hex_list(scene)
    if len(scene.mc_pbr_sets) == 0 and not used_colors and not os.path.isfile(lib_path):
        return 0
    baseline = _baseline(scene)
    records = []
    signatures = {}
    for item in scene.mc_pbr_sets:
        record = _serialize_item_for_db(item)
        signature = _signature(record)
        if baseline.get(item.name) != signature or not os.path.isfile(lib_path):
            records.append(record)
        signatures[item.name] = signature
    if records or not os.path.isfile(lib_path):
        db.save_library_materials(lib_path, records, used_colors=used_colors if not os.path.isfile(lib_path) else None)
    baseline.clear()
    baseline.update(signatures)
    mark_scene_images_clean(scene)
    return len(records)


def flush_dirty_sets(scene) -> int:
    """Auto-flush painted in-memory images to `library.sqlite` and clear Blender's `is_dirty` flag."""
    if _SUPPRESS_CALLBACKS or scene is None:
        return 0
    dirty_items = [item for item in scene.mc_pbr_sets if is_set_dirty(item)]
    if not dirty_items:
        return 0
    records = [_serialize_item_for_db(item) for item in dirty_items]
    db.upsert_library_materials(library_db_abs(scene), records)
    _baseline(scene).update({r["name"]: _signature(r) for r in records})
    for item in dirty_items:
        mark_set_images_clean(item)
    return len(dirty_items)


def save_all_libraries() -> int:
    total = 0
    for scene in bpy.data.scenes:
        try:
            total += save_library(scene)
        except Exception:
            traceback.print_exc()
    return total


def _remove_unused_set_datablocks(scene, old_materials, old_images) -> None:
    for mat in old_materials:
        if mat is not None and mat.users == 0:
            try:
                bpy.data.materials.remove(mat)
            except Exception:
                pass
    for img in old_images:
        if img is None:
            continue
        if any(getattr(item, k, None) == img for item in scene.mc_pbr_sets for k in channels.CHANNEL_KEYS):
            continue
        try:
            if img.users > int(img.use_fake_user):
                continue
            img.use_fake_user = False
            if img.users == 0:
                bpy.data.images.remove(img)
        except Exception:
            pass


def load_library(scene) -> int:
    """Rebuild `scene.mc_pbr_sets` purely from `library.sqlite` into in-memory Blender images."""
    global _SUPPRESS_CALLBACKS
    if scene is None:
        return 0
    lib_path = library_db_abs(scene)
    prev = active_set(scene)
    prev_name = prev.name if prev is not None else ""

    previous = {item.name: (item.material, {key: getattr(item, key) for key in channels.CHANNEL_KEYS})
                for item in scene.mc_pbr_sets} if _LOADED_LIBRARIES.get(scene.session_uid, lib_path) == lib_path else {}
    old_materials = [item.material for item in scene.mc_pbr_sets]
    old_images = [
        getattr(item, key, None)
        for item in scene.mc_pbr_sets
        for key in channels.CHANNEL_KEYS
    ]

    records = db.load_library_materials(lib_path) if os.path.isfile(lib_path) else []

    _SUPPRESS_CALLBACKS = True
    try:
        scene.mc_pbr_sets.clear()
        for rec in records:
            res = int(rec["resolution"])
            item = scene.mc_pbr_sets.add()
            item.name = unique_set_name(scene, rec["name"])
            item.resolution = res
            old_mat, images = previous.get(item.name, (None, {}))
            item.material = old_mat
            item.normal_mode = rec["normal_mode"] if rec["normal_mode"] in {"HEIGHT", "IMAGE"} else "HEIGHT"
            enabled = db.enabled_keys_from_mask(rec["enabled_mask"])
            op_row = rec["channels"].get("opacity")
            if op_row and op_row[0] != "default":
                enabled.add("opacity")
            arrays = db.decode_authoring_arrays(res, rec["channels"])
            for key in channels.CHANNEL_KEYS:
                if key in enabled:
                    img = create_or_update_memory_image(item.name, key, arrays[key], existing=images.get(key))
                    setattr(item, key, img)
                    if key != "albedo":
                        setattr(item, f"use_{key}", True)
                else:
                    setattr(item, key, None)
                    if key != "albedo":
                        setattr(item, f"use_{key}", False)
            build_set_material(item, force=True)
            palette.prime_canvas_baseline(item.albedo)

        if len(scene.mc_pbr_sets) > 0:
            idx = next(
                (i for i, s in enumerate(scene.mc_pbr_sets) if s.name == prev_name),
                0,
            )
            scene.mc_pbr_active_index = idx
        else:
            scene.mc_pbr_active_index = 0
    finally:
        _SUPPRESS_CALLBACKS = False

    _LOADED_LIBRARIES[scene.session_uid] = lib_path
    baseline = _baseline(scene)
    baseline.clear()
    baseline.update({item.name: _signature(_serialize_item_for_db(item)) for item in scene.mc_pbr_sets})
    _remove_unused_set_datablocks(scene, old_materials, old_images)
    palette.load_used_colors_from_db(scene)
    from . import blocks

    blocks.recompute_all_block_resolutions(scene)
    from ..studio.assets import refresh_slots
    refresh_slots(scene)
    apply_active_set(scene)
    return len(scene.mc_pbr_sets)


def ensure_current_set(scene):
    lib_path = library_db_abs(scene)
    if os.path.isfile(lib_path):
        load_library(scene)
    return active_set(scene)


def on_set_normal_changed(item):
    if _SUPPRESS_CALLBACKS:
        return
    try:
        for scene in bpy.data.scenes:
            for index, existing in enumerate(scene.mc_pbr_sets):
                if same_struct(existing, item):
                    save_library(scene)
                    if int(scene.mc_pbr_active_index) == index:
                        build_set_material(item, force=True)
                        apply_active_set(scene)
                        apply_channel(scene, set_editor=False)
                    return
    except Exception:
        traceback.print_exc()


def on_channel_usage_changed(item):
    """Enable/disable an authoring channel; allocate an in-memory image when turning on."""
    global _SUPPRESS_CALLBACKS
    if _SUPPRESS_CALLBACKS:
        return
    try:
        for scene in bpy.data.scenes:
            for index, existing in enumerate(scene.mc_pbr_sets):
                if not same_struct(existing, item):
                    continue
                if bool(getattr(item, "use_opacity", False)):
                    allowed, reason = can_enable_opacity_on_set(scene, item)
                    if not allowed:
                        _SUPPRESS_CALLBACKS = True
                        try:
                            item.use_opacity = False
                        finally:
                            _SUPPRESS_CALLBACKS = False
                        scene.mc_pbr_status = reason
                        return
                size = max(8, int(item.resolution or 32))
                for key in channels.CHANNEL_KEYS:
                    if not channel_enabled(item, key):
                        continue
                    if getattr(item, key, None) is not None:
                        continue
                    array = channels.default_array(key, size)
                    setattr(item, key, create_or_update_memory_image(item.name, key, array))
                save_library(scene)
                if int(scene.mc_pbr_active_index) == index:
                    build_set_material(item, force=True)
                    apply_active_set(scene)
                    active_ch = getattr(scene, "mc_pbr_active_channel", "albedo")
                    if not channel_enabled(item, active_ch):
                        scene.mc_pbr_active_channel = "albedo"
                    else:
                        apply_channel(scene, set_editor=False)
                return
    except Exception:
        traceback.print_exc()


def create_set(scene, name: str, resolution: int = 16):
    if resolution not in {16, 32, 64, 128}:
        resolution = 16
    candidate = unique_set_name(scene, name)

    item = scene.mc_pbr_sets.add()
    item.name = candidate
    item.resolution = resolution

    for key in channels.CHANNEL_KEYS:
        if not channel_enabled(item, key):
            continue
        array = channels.default_array(key, resolution)
        setattr(item, key, create_or_update_memory_image(item.name, key, array))

    palette.prime_canvas_baseline(item.albedo)
    item.material = build_set_material(item)
    scene.mc_pbr_preview_target = "SET"
    scene.mc_pbr_active_index = len(scene.mc_pbr_sets) - 1
    scene.mc_pbr_last_resolution = str(resolution)
    save_library(scene)
    apply_active_set(scene)
    scene.mc_pbr_status = f"已在资产库创建材质 {item.name} ({resolution}x{resolution})"
    return item


def rename_set(scene, index: int, new_name: str):
    if not (0 <= index < len(scene.mc_pbr_sets)):
        return None
    item = scene.mc_pbr_sets[index]
    old_name = item.name
    candidate = unique_set_name(scene, new_name)
    if candidate == old_name:
        return item

    save_library(scene)
    item.name = candidate

    for key in channels.CHANNEL_KEYS:
        image = getattr(item, key, None)
        if image is None:
            continue
        desired = f"MC_{safe_filename(candidate)}_{channels.BY_KEY[key]['label']}"
        if bpy.data.images.get(desired) is None:
            image.name = desired

    if item.material is not None and item.material.name.startswith("MC_Preview_"):
        desired_material = f"MC_Preview_{safe_filename(candidate)}"
        if bpy.data.materials.get(desired_material) is None:
            item.material.name = desired_material

    from . import blocks

    blocks.replace_material_references(scene, old_name, candidate)
    db.rename_library_material(library_db_abs(scene), old_name, candidate)
    save_library(scene)
    blocks.save_draft_roster(scene)
    apply_active_set(scene)
    apply_block_preview(scene)
    scene.mc_pbr_status = f"已重命名材质 {old_name} -> {candidate}"
    return item


def duplicate_set(scene):
    global _SUPPRESS_CALLBACKS
    source = active_set(scene)
    if source is None:
        return None
    target = create_set(scene, f"{source.name}_copy", int(source.resolution))
    _SUPPRESS_CALLBACKS = True
    try:
        for key in channels.CHANNEL_KEYS:
            if key != "albedo":
                setattr(target, f"use_{key}", channel_enabled(source, key))
        target.normal_mode = source.normal_mode
    finally:
        _SUPPRESS_CALLBACKS = False

    for key in channels.CHANNEL_KEYS:
        source_image = getattr(source, key, None)
        if source_image is None:
            continue
        array = read_pixels(source_image)
        if array is None:
            continue
        array = resize_nearest(array, int(target.resolution))
        target_image = create_or_update_memory_image(
            target.name, key, array, existing=getattr(target, key, None)
        )
        setattr(target, key, target_image)

    build_set_material(target, force=True)
    save_library(scene)
    apply_active_set(scene)
    scene.mc_pbr_status = f"已复制材质 {source.name} -> {target.name}"
    return target


def delete_set(scene, index=None):
    if len(scene.mc_pbr_sets) == 0:
        return False
    if index is None:
        index = int(scene.mc_pbr_active_index)
    index = max(0, min(index, len(scene.mc_pbr_sets) - 1))
    item = scene.mc_pbr_sets[index]
    deleted_name = item.name
    old_material = item.material
    old_images = [getattr(item, key, None) for key in channels.CHANNEL_KEYS]

    scene.mc_pbr_sets.remove(index)
    scene.mc_pbr_active_index = (
        0 if len(scene.mc_pbr_sets) == 0 else min(index, len(scene.mc_pbr_sets) - 1)
    )
    db.delete_library_material(library_db_abs(scene), deleted_name)

    from . import blocks

    blocks.replace_material_references(scene, deleted_name, "")
    blocks.recompute_all_block_resolutions(scene)
    blocks.save_draft_roster(scene)

    apply_active_set(scene)
    apply_block_preview(scene)
    _remove_unused_set_datablocks(scene, [old_material], old_images)

    scene.mc_pbr_status = f"已从资产库删除材质 {deleted_name}"
    return True


def reset_channel(scene, key: str) -> bool:
    item = active_set(scene)
    if item is None or key not in channels.CHANNEL_KEYS or not channel_enabled(item, key):
        return False
    image = getattr(item, key, None)
    if image is None:
        return False
    array = channels.default_array(key, max(8, int(item.resolution or 16)))
    write_pixels(image, array)
    if key == "albedo":
        palette.prime_canvas_baseline(image)
    save_library(scene)
    scene.mc_pbr_status = f"已重置通道 {key}"
    return True


def bake_normal_from_height(scene) -> bool:
    item = active_set(scene)
    if item is None:
        return False
    size = max(8, int(item.resolution or 16))
    height = channel_array(item, "height")[..., 0]
    r, g, b = normal_from_height(height, size, channels.HEIGHT_SPAN, directx=False)
    array = np.ones((size, size, 4), dtype=np.float32)
    array[..., 0] = r
    array[..., 1] = g
    array[..., 2] = b
    item.normal = create_or_update_memory_image(item.name, "normal", array, existing=item.normal)
    item.use_normal = True
    item.normal_mode = "IMAGE"
    save_library(scene)
    build_set_material(item, force=True)
    apply_active_set(scene)
    scene.mc_pbr_status = f"已从高度烘焙法线并写入资产库: {item.name}"
    return True


def on_library_db_changed(scene):
    if _SUPPRESS_CALLBACKS or scene is None:
        return
    try:
        count = load_library(scene)
        scene.mc_pbr_status = f"已切换资产母库: {library_db_abs(scene)}（{count} 套材质）"
    except Exception:
        traceback.print_exc()
