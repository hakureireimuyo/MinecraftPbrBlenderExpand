"""Texture set lifecycle, recovery and RNA updates."""
import os
import traceback

import bpy
import numpy as np

from . import channels
from .records import (
    BLOCK_FACE_ATTRS,
    FACE_SLOTS,
    channel_enabled,
    same_struct,
    source_dir_has_files,
    source_dir_rel,
    textures_root_abs,
    active_set,
    safe_filename,
    unique_block_name,
    unique_set_name,
)
from .images import (
    channel_array,
    create_external_image,
    load_or_reuse_image,
    normal_from_height,
    read_pixels,
    resize_nearest,
    write_pixels,
    save_image_file,
)
from .materials import update_normal_strength_nodes, build_set_material
from .preview import (
    apply_active_set,
    apply_block_preview,
    apply_channel,
)


_SUPPRESS_CALLBACKS = False


def _recover_sets_from_sources(scene) -> int:
    """Rebuild set records from textures_src/<set>/<channel>.png after a reload."""
    root = textures_root_abs()
    if not os.path.isdir(root):
        return 0
    recovered = 0
    for entry in sorted(os.listdir(root)):
        dir_path = os.path.join(root, entry)
        if not os.path.isdir(dir_path):
            continue
        albedo_path = os.path.join(dir_path, channels.FILE_NAMES["albedo"])
        if not os.path.isfile(albedo_path):
            continue
        if any(item.name == safe_filename(entry) for item in scene.mc_pbr_sets):
            continue

        albedo = load_or_reuse_image(albedo_path, "albedo", entry)
        if albedo is None or albedo.size[0] <= 0:
            continue
        item = scene.mc_pbr_sets.add()
        item.name = unique_set_name(scene, entry)
        item.resolution = int(albedo.size[0])
        item.source_dir = bpy.path.relpath(dir_path) + "/"
        item.normal_mode = "HEIGHT"
        item.normal_strength = 1.0
        item.albedo = albedo
        for key in channels.CHANNEL_KEYS:
            if key == "albedo":
                continue
            path = os.path.join(dir_path, channels.FILE_NAMES[key])
            if os.path.isfile(path):
                setattr(item, key, load_or_reuse_image(path, key, entry))
                setattr(item, "use_{:s}".format(key), True)
            else:
                setattr(item, "use_{:s}".format(key), False)

        material = None
        if recovered == 0:
            material = bpy.data.materials.get("MC_Preview")
        if material is None:
            material = build_set_material(item)
        else:
            item.material = material
            build_set_material(item, force=True)
        recovered += 1

    if recovered and len(scene.mc_pbr_blocks) == 0:
        first = scene.mc_pbr_sets[0]
        block = scene.mc_pbr_blocks.add()
        block.name = unique_block_name(scene, first.name)
        block.resolution = int(first.resolution)
        block.all_set = first.name
    return recovered


def on_set_normal_changed(item):
    if _SUPPRESS_CALLBACKS:
        return
    try:
        for scene in bpy.data.scenes:
            for index, existing in enumerate(scene.mc_pbr_sets):
                if same_struct(existing, item):
                    if int(scene.mc_pbr_active_index) == index:
                        # normal_strength drags should not rebuild the node tree;
                        # only mode changes (graph mismatch) need a full rebuild.
                        if update_normal_strength_nodes(item):
                            return
                        build_set_material(item, force=True)
                        apply_active_set(scene)
                        apply_channel(scene, set_editor=False)
                    return
    except Exception:
        traceback.print_exc()


def on_channel_usage_changed(item):
    """Enable/disable a source map; create a default image when turning it on."""
    if _SUPPRESS_CALLBACKS:
        return
    try:
        for scene in bpy.data.scenes:
            for index, existing in enumerate(scene.mc_pbr_sets):
                if not same_struct(existing, item):
                    continue
                size = max(8, int(item.resolution or 32))
                for key in channels.CHANNEL_KEYS:
                    if not channel_enabled(item, key):
                        continue
                    if getattr(item, key, None) is not None:
                        continue
                    array = channels.default_array(key, size)
                    setattr(item, key, create_external_image(item, key, array))
                if int(scene.mc_pbr_active_index) == index:
                    build_set_material(item, force=True)
                    apply_active_set(scene)
                    apply_channel(scene, set_editor=False)
                return
    except Exception:
        traceback.print_exc()


def ensure_current_set(scene):
    global _SUPPRESS_CALLBACKS
    if len(scene.mc_pbr_sets) > 0:
        return active_set(scene)

    legacy_images = {
        key: bpy.data.images.get(name)
        for key, name in channels.LEGACY_IMAGE_NAMES.items()
    }
    item = None
    if any(legacy_images.values()):
        item = scene.mc_pbr_sets.add()
        item.name = unique_set_name(scene, "stone")
        albedo = legacy_images.get("albedo")
        if albedo is not None and albedo.size[0] > 0:
            item.resolution = int(albedo.size[0])
        item.source_dir = source_dir_rel(item.name)
        try:
            os.makedirs(bpy.path.abspath(item.source_dir), exist_ok=True)
        except OSError:
            pass
        _SUPPRESS_CALLBACKS = True
        try:
            for key, image in legacy_images.items():
                setattr(item, key, image)
                setattr(item, "use_{:s}".format(key), True)
        finally:
            _SUPPRESS_CALLBACKS = False
        item.material = bpy.data.materials.get("MC_Preview")
        if item.material is None:
            build_set_material(item)
        else:
            # Rebuild the old graph with the current height-first structure.
            build_set_material(item, force=True)

        if len(scene.mc_pbr_blocks) == 0:
            block = scene.mc_pbr_blocks.add()
            block.name = item.name
            block.resolution = int(item.resolution)
            block.all_set = item.name
    else:
        _SUPPRESS_CALLBACKS = True
        try:
            recovered = _recover_sets_from_sources(scene)
        finally:
            _SUPPRESS_CALLBACKS = False
        if not recovered:
            return None
        item = active_set(scene)

    scene.mc_pbr_active_index = 0
    scene.mc_pbr_active_block_index = 0
    apply_active_set(scene)
    return item


def create_set(scene, name: str, resolution: int = 32):
    resolution = max(8, min(2048, int(resolution or 32)))
    candidate = unique_set_name(scene, name)
    suffix = 1
    while source_dir_has_files(candidate):
        suffix += 1
        candidate = unique_set_name(scene, "{:s}_{:d}".format(safe_filename(name), suffix))

    item = scene.mc_pbr_sets.add()
    item.name = candidate
    item.resolution = resolution
    item.source_dir = source_dir_rel(candidate)
    try:
        os.makedirs(bpy.path.abspath(item.source_dir), exist_ok=True)
    except OSError:
        pass

    for key in channels.CHANNEL_KEYS:
        if not channel_enabled(item, key):
            continue
        array = channels.default_array(key, resolution)
        setattr(item, key, create_external_image(item, key, array))

    item.material = build_set_material(item)
    scene.mc_pbr_active_index = len(scene.mc_pbr_sets) - 1
    scene.mc_pbr_last_resolution = str(resolution)
    apply_active_set(scene)
    scene.mc_pbr_status = "Created {:s} ({:d}x{:d})".format(item.name, resolution, resolution)
    return item


def rename_set(scene, index: int, new_name: str):
    if not (0 <= index < len(scene.mc_pbr_sets)):
        return None
    item = scene.mc_pbr_sets[index]
    old_name = item.name
    candidate = unique_set_name(scene, new_name)
    if candidate == old_name:
        return item

    old_dir = bpy.path.abspath(item.source_dir)
    new_dir = os.path.join(textures_root_abs(), safe_filename(candidate))
    moved = False
    if os.path.isdir(old_dir) and os.path.abspath(old_dir) != os.path.abspath(new_dir):
        try:
            if os.path.isdir(new_dir):
                if not os.listdir(new_dir):
                    os.rmdir(new_dir)
                else:
                    raise OSError("destination source directory is not empty")
            os.rename(old_dir, new_dir)
            moved = True
        except OSError:
            moved = False

    item.name = candidate
    if moved:
        item.source_dir = bpy.path.relpath(new_dir) + "/"

    for key in channels.CHANNEL_KEYS:
        image = getattr(item, key, None)
        if image is None:
            continue
        desired = "MC_{:s}_{:s}".format(
            safe_filename(candidate), channels.BY_KEY[key]["label"]
        )
        if bpy.data.images.get(desired) is None:
            image.name = desired
        if moved and image.filepath:
            image.filepath = bpy.path.relpath(
                os.path.join(new_dir, channels.FILE_NAMES[key])
            )

    if item.material is not None and item.material.name.startswith("MC_Preview_"):
        desired_material = "MC_Preview_{:s}".format(safe_filename(candidate))
        if bpy.data.materials.get(desired_material) is None:
            item.material.name = desired_material

    for block in scene.mc_pbr_blocks:
        if block.all_set == old_name:
            block.all_set = candidate
        for face in FACE_SLOTS:
            attr = "{}_set".format(face)
            if getattr(block, attr, "") == old_name:
                setattr(block, attr, candidate)

    apply_active_set(scene)
    apply_block_preview(scene)
    scene.mc_pbr_status = "Renamed material {:s} -> {:s}".format(old_name, candidate)
    return item


def duplicate_set(scene):
    global _SUPPRESS_CALLBACKS
    source = active_set(scene)
    if source is None:
        return None
    target = create_set(scene, "{:s}_copy".format(source.name), source.resolution)
    _SUPPRESS_CALLBACKS = True
    try:
        for key in channels.CHANNEL_KEYS:
            setattr(target, "use_{:s}".format(key), channel_enabled(source, key))
        target.normal_mode = source.normal_mode
        target.normal_strength = source.normal_strength
    finally:
        _SUPPRESS_CALLBACKS = False

    for key in channels.CHANNEL_KEYS:
        source_image = getattr(source, key, None)
        if source_image is None:
            continue
        target_image = getattr(target, key, None)
        if target_image is None:
            array = channels.default_array(key, target.resolution)
            target_image = create_external_image(target, key, array)
            setattr(target, key, target_image)
        array = read_pixels(source_image)
        if array is None:
            continue
        array = resize_nearest(array, target.resolution)
        write_pixels(target_image, array)
        save_image_file(target_image)
    build_set_material(target, force=True)
    apply_active_set(scene)
    scene.mc_pbr_status = "Duplicated {:s} -> {:s}".format(source.name, target.name)
    return target


def _material_used_by_other_sets(scene, material) -> bool:
    return any(item.material == material for item in scene.mc_pbr_sets)


def _image_used_by_other_sets(scene, image) -> bool:
    for item in scene.mc_pbr_sets:
        for key in channels.CHANNEL_KEYS:
            if getattr(item, key, None) == image:
                return True
    return False


def _clear_block_references(scene, set_name: str):
    for block in scene.mc_pbr_blocks:
        for attr in BLOCK_FACE_ATTRS:
            if getattr(block, attr, "") == set_name:
                setattr(block, attr, "")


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
    if len(scene.mc_pbr_sets) == 0:
        scene.mc_pbr_active_index = 0
    else:
        scene.mc_pbr_active_index = min(index, len(scene.mc_pbr_sets) - 1)
    apply_active_set(scene)
    _clear_block_references(scene, deleted_name)
    apply_block_preview(scene)

    if old_material is not None and not _material_used_by_other_sets(scene, old_material):
        try:
            bpy.data.materials.remove(old_material)
        except Exception:
            pass

    for image in old_images:
        if image is None:
            continue
        if _image_used_by_other_sets(scene, image):
            continue
        try:
            image.use_fake_user = False
            if image.users == 0:
                bpy.data.images.remove(image)
        except Exception:
            pass

    scene.mc_pbr_status = "Deleted set {:s}".format(deleted_name)
    return True


def reset_channel(scene, key: str) -> bool:
    item = active_set(scene)
    if item is None or key not in channels.CHANNEL_KEYS:
        return False
    if not channel_enabled(item, key):
        return False
    image = getattr(item, key, None)
    if image is None:
        return False
    array = channels.default_array(key, max(8, int(item.resolution or 32)))
    write_pixels(image, array)
    save_image_file(image)
    scene.mc_pbr_status = "Reset {:s} to default".format(key)
    return True


def bake_normal_from_height(scene):
    item = active_set(scene)
    if item is None:
        return False
    size = max(8, int(item.resolution or 32))
    height = channel_array(item, "height")[..., 0]
    strength = max(0.0, float(item.normal_strength))
    r, g, _ = normal_from_height(height, size, strength, directx=False)
    array = np.ones((size, size, 4), dtype=np.float32)
    array[..., 0] = r
    array[..., 1] = g
    array[..., 2] = 1.0
    array[..., 3] = 1.0
    image = item.normal
    if image is None:
        image = create_external_image(item, "normal", array)
        item.normal = image
    else:
        write_pixels(image, array)
        save_image_file(image)
    item.use_normal = True
    item.normal_mode = "IMAGE"
    build_set_material(item, force=True)
    apply_active_set(scene)
    scene.mc_pbr_status = "Baked normal from height for {:s}".format(item.name)
    return True
