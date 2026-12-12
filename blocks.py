"""Block lifecycle and resolution validation."""
import traceback

import bpy

from .records import (
    FACE_SLOTS,
    same_struct,
    set_by_name,
    active_block,
    active_set,
    unique_block_name,
    unique_set_name,
)
from .preview import apply_active_set, apply_block_preview
from .texture_sets import create_set
from .studio import ensure_studio


_BLOCK_VALIDATION_GUARD = False
_BLOCK_MODE_GUARD = False


def validate_block_resolution(scene, block):
    """All faces of one block must share one resolution. Clear mismatches."""
    global _BLOCK_VALIDATION_GUARD
    if _BLOCK_VALIDATION_GUARD:
        return
    _BLOCK_VALIDATION_GUARD = True
    try:
        if block.show_faces:
            base = int(block.resolution or 0)
        else:
            all_set = set_by_name(scene, block.all_set)
            base = int(all_set.resolution) if all_set is not None else int(block.resolution or 0)
        if base <= 0:
            for face in FACE_SLOTS:
                face_set = set_by_name(scene, getattr(block, "{}_set".format(face), ""))
                if face_set is not None:
                    base = int(face_set.resolution)
                    break
        block.resolution = max(0, base)
        if base <= 0:
            return
        if block.show_faces:
            for face in FACE_SLOTS:
                attr = "{}_set".format(face)
                face_set = set_by_name(scene, getattr(block, attr, ""))
                if face_set is not None and int(face_set.resolution) != base:
                    setattr(block, attr, "")
                    scene.mc_pbr_status = (
                        "分辨率不一致：{0} 面已清空（方块要求 {1}px）".format(face, base)
                    )
    finally:
        _BLOCK_VALIDATION_GUARD = False


def on_block_show_faces_changed(block_item):
    global _BLOCK_MODE_GUARD
    if _BLOCK_MODE_GUARD:
        return
    _BLOCK_MODE_GUARD = True
    try:
        for scene in bpy.data.scenes:
            for index, block in enumerate(scene.mc_pbr_blocks):
                if not same_struct(block, block_item):
                    continue
                if block.show_faces:
                    if block.all_set:
                        for face in FACE_SLOTS:
                            attr = "{}_set".format(face)
                            if not getattr(block, attr, ""):
                                setattr(block, attr, block.all_set)
                elif not block.all_set:
                    for face in FACE_SLOTS:
                        value = getattr(block, "{}_set".format(face), "")
                        if value:
                            block.all_set = value
                            break
                validate_block_resolution(scene, block)
                if int(scene.mc_pbr_active_block_index) == index:
                    apply_block_preview(scene)
                return
    finally:
        _BLOCK_MODE_GUARD = False


def on_block_face_changed(block_item):
    if _BLOCK_MODE_GUARD:
        return
    try:
        for scene in bpy.data.scenes:
            for index, block in enumerate(scene.mc_pbr_blocks):
                if same_struct(block, block_item):
                    validate_block_resolution(scene, block)
                    if int(scene.mc_pbr_active_block_index) == index:
                        apply_block_preview(scene)
                    return
    except Exception:
        traceback.print_exc()


def create_block(scene, name: str):
    ensure_studio(scene)
    block = scene.mc_pbr_blocks.add()
    block.name = unique_block_name(scene, name)
    active = active_set(scene)
    if active is not None:
        block.resolution = int(active.resolution)
        block.all_set = active.name
    scene.mc_pbr_active_block_index = len(scene.mc_pbr_blocks) - 1
    validate_block_resolution(scene, block)
    apply_block_preview(scene)
    scene.mc_pbr_status = "Created block {:s}".format(block.name)
    return block


def create_block_with_material(scene, name: str, resolution: int = 32):
    ensure_studio(scene)
    block_name = unique_block_name(scene, name)
    material_name = unique_set_name(scene, "{:s}_mat".format(block_name))
    item = create_set(scene, material_name, resolution)
    block = scene.mc_pbr_blocks.add()
    block.name = block_name
    block.resolution = int(item.resolution)
    block.show_faces = False
    block.all_set = item.name
    scene.mc_pbr_active_block_index = len(scene.mc_pbr_blocks) - 1
    scene.mc_pbr_active_index = [s.name for s in scene.mc_pbr_sets].index(item.name)
    validate_block_resolution(scene, block)
    apply_active_set(scene)
    scene.mc_pbr_status = "Created block {:s} + material {:s}".format(block.name, item.name)
    return block


def delete_block(scene, index=None):
    if len(scene.mc_pbr_blocks) == 0:
        return False
    if index is None:
        index = int(scene.mc_pbr_active_block_index)
    index = max(0, min(index, len(scene.mc_pbr_blocks) - 1))
    scene.mc_pbr_blocks.remove(index)
    if len(scene.mc_pbr_blocks) == 0:
        scene.mc_pbr_active_block_index = 0
    else:
        scene.mc_pbr_active_block_index = min(index, len(scene.mc_pbr_blocks) - 1)
    apply_block_preview(scene)
    scene.mc_pbr_status = "Deleted block at index {:d}".format(index)
    return True


def clear_block_face(scene, face: str):
    block = active_block(scene)
    if block is None or face not in FACE_SLOTS:
        return False
    setattr(block, "{}_set".format(face), "")
    apply_block_preview(scene)
    return True


def block_all_from_active(scene):
    block = active_block(scene)
    active = active_set(scene)
    if block is None or active is None:
        return False
    block.all_set = active.name
    apply_block_preview(scene)
    return True
