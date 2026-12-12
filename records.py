"""Scene records, naming, paths, and face lookups."""
import os
import re

import bpy

from . import channels


FACE_SLOTS = channels.FACE_SLOTS
BLOCK_FACE_ATTRS = ("all_set",) + tuple("{}_set".format(face) for face in FACE_SLOTS)
BLOCK_FACE_LABELS = (("all", "All"),) + tuple((face, channels.FACE_LABELS[face]) for face in FACE_SLOTS)


def safe_filename(name: str) -> str:
    base = re.sub(r"[^\w\-]+", "_", (name or "").strip(), flags=re.UNICODE)
    base = base.strip(" .")
    return base or "block"


def _project_root() -> str:
    if bpy.data.filepath:
        return os.path.dirname(bpy.data.filepath)
    return os.getcwd()


def textures_root_abs() -> str:
    return os.path.join(_project_root(), "textures_src")


def source_dir_rel(name: str) -> str:
    return "//textures_src/{:s}/".format(safe_filename(name))


def abs_source_dir(item) -> str:
    return bpy.path.abspath(item.source_dir)


def export_root_abs(scene) -> str:
    raw = scene.mc_pbr_export_root or "//exports/labpbr/"
    path = bpy.path.abspath(raw)
    if not path:
        path = os.path.join(_project_root(), "exports", "labpbr")
    return path


def source_dir_has_files(name: str) -> bool:
    path = os.path.join(textures_root_abs(), safe_filename(name))
    if not os.path.isdir(path):
        return False
    try:
        return next(os.scandir(path), None) is not None
    except OSError:
        return False


def unique_set_name(scene, name: str) -> str:
    base = safe_filename(name)
    used = {item.name for item in scene.mc_pbr_sets}
    candidate = base
    index = 2
    while candidate in used:
        candidate = "{:s}_{:d}".format(base, index)
        index += 1
    return candidate


def unique_block_name(scene, name: str) -> str:
    base = safe_filename(name)
    used = {item.name for item in scene.mc_pbr_blocks}
    candidate = base
    index = 2
    while candidate in used:
        candidate = "{:s}_{:d}".format(base, index)
        index += 1
    return candidate


def active_set(scene):
    index = int(scene.mc_pbr_active_index)
    if 0 <= index < len(scene.mc_pbr_sets):
        return scene.mc_pbr_sets[index]
    return None


def active_block(scene):
    index = int(scene.mc_pbr_active_block_index)
    if 0 <= index < len(scene.mc_pbr_blocks):
        return scene.mc_pbr_blocks[index]
    return None


def active_channel_key(scene) -> str:
    key = scene.mc_pbr_active_channel
    return key if key in channels.CHANNEL_KEYS else "albedo"


def channel_enabled(item, key: str) -> bool:
    if key == "albedo":
        return True
    return bool(getattr(item, "use_{:s}".format(key), True))


def set_by_name(scene, name: str):
    if not name:
        return None
    for item in scene.mc_pbr_sets:
        if item.name == name:
            return item
    return None


def same_struct(a, b) -> bool:
    try:
        return a.as_pointer() == b.as_pointer()
    except Exception:
        return a == b


def face_material(scene, block, face):
    if block.show_faces:
        return set_by_name(scene, getattr(block, "{}_set".format(face), ""))
    return set_by_name(scene, block.all_set)
