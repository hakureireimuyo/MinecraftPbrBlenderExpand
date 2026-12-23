"""Scene records, naming, decoupled SQLite database paths, and face lookups."""
import os
import re

import bpy

from . import channels


FACE_SLOTS = channels.FACE_SLOTS
BLOCK_FACE_ATTRS = ("all_set",) + tuple("{}_set".format(face) for face in FACE_SLOTS)
BLOCK_FACE_LABELS = (("all", "All"),) + tuple((face, channels.FACE_LABELS[face]) for face in FACE_SLOTS)

DEFAULT_LIBRARY_DB = "//library.sqlite"
DEFAULT_GAME_DB = "//../pbr/materials.sqlite"


def safe_filename(name: str) -> str:
    base = re.sub(r"[^\w\-]+", "_", (name or "").strip(), flags=re.UNICODE)
    base = base.strip(" .")
    return base or "material"


def active_scene(scene=None):
    if scene is not None:
        return scene
    try:
        ctx_scene = getattr(bpy.context, "scene", None)
        if ctx_scene is not None:
            return ctx_scene
    except Exception:
        pass
    try:
        if len(bpy.data.scenes) > 0:
            return bpy.data.scenes[0]
    except Exception:
        pass
    return None


def _project_root() -> str:
    if bpy.data.filepath:
        return os.path.dirname(os.path.abspath(bpy.data.filepath))
    return os.getcwd()


def resolve_path(raw: str, fallback_parts: tuple[str, ...]) -> str:
    text = (raw or "").strip()
    if not text:
        return os.path.abspath(os.path.join(_project_root(), *fallback_parts))
    if bpy.data.filepath:
        resolved = bpy.path.abspath(text)
        if resolved:
            return os.path.abspath(resolved)
    if text.startswith("//"):
        rel = text[2:].lstrip("/\\")
        return os.path.abspath(os.path.join(_project_root(), rel))
    return os.path.abspath(text)


def library_db_abs(scene=None) -> str:
    scene = active_scene(scene)
    raw = getattr(scene, "mc_pbr_library_db", "") if scene is not None else ""
    return resolve_path(raw or DEFAULT_LIBRARY_DB, ("library.sqlite",))


def game_db_abs(scene=None) -> str:
    scene = active_scene(scene)
    raw = getattr(scene, "mc_pbr_game_db", "") if scene is not None else ""
    return resolve_path(raw or DEFAULT_GAME_DB, ("..", "pbr", "materials.sqlite"))


def upgrade_project_paths(scene) -> None:
    if scene is None:
        return
    if not (getattr(scene, "mc_pbr_library_db", "") or "").strip():
        scene["mc_pbr_library_db"] = DEFAULT_LIBRARY_DB
    if not (getattr(scene, "mc_pbr_game_db", "") or "").strip():
        scene["mc_pbr_game_db"] = DEFAULT_GAME_DB


def unique_set_name(scene, name: str) -> str:
    base = safe_filename(name)
    used = {item.name for item in scene.mc_pbr_sets}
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


def face_material_name(block, face: str) -> str:
    if block is None:
        return ""
    if block.show_faces:
        return (getattr(block, "{}_set".format(face), "") or "").strip()
    return (block.all_set or "").strip()


def face_material(scene, block, face):
    return set_by_name(scene, face_material_name(block, face))


def block_id_of(block) -> str:
    if block is None:
        return ""
    return (getattr(block, "block_id", "") or getattr(block, "name", "") or "").strip()


def is_block_bound(block) -> bool:
    if block is None:
        return False
    if block.show_faces:
        return any(bool((getattr(block, "{}_set".format(f), "") or "").strip()) for f in FACE_SLOTS)
    return bool((block.all_set or "").strip())


def block_binding_summary(block) -> str:
    if block is None or not is_block_bound(block):
        return "未配对"
    if not block.show_faces:
        return block.all_set
    assigned = [
        (getattr(block, "{}_set".format(f), "") or "").strip()
        for f in FACE_SLOTS
    ]
    non_empty = [m for m in assigned if m]
    unique = sorted(set(non_empty))
    if len(non_empty) == 6 and len(unique) == 1:
        return unique[0]
    return "六面 {:d}/6".format(len(non_empty))


def material_use_count(scene, set_name: str) -> int:
    if not set_name:
        return 0
    count = 0
    for block in scene.mc_pbr_blocks:
        if any(face_material_name(block, face) == set_name for face in FACE_SLOTS):
            count += 1
    return count
