"""Roster-only block bindings and direct publishing to the game SQLite resource database."""
from __future__ import annotations

import traceback

import bpy

from ..storage import db
from ..studio.preview import apply_active_set, apply_block_preview, focus_set_by_name
from ..studio.assets import refresh_slots
from .records import (
    FACE_SLOTS,
    active_block,
    active_set,
    block_id_of,
    block_uses_set,
    game_db_abs,
    is_block_bound,
    library_db_abs,
    primary_block_set_name,
    same_struct,
    set_by_name,
    set_has_opacity,
)

_DRAFT_BASELINES = {}
_ROSTER_GUARD = False
_BLOCK_VALIDATION_GUARD = False
_BLOCK_MODE_GUARD = False


def recompute_block_resolution(scene, block) -> int:
    if block is None:
        return 0
    if block.show_faces:
        for face in FACE_SLOTS:
            face_set = set_by_name(scene, getattr(block, f"{face}_set", ""))
            if face_set is not None:
                block.resolution = int(face_set.resolution)
                return block.resolution
    else:
        all_set = set_by_name(scene, block.all_set)
        if all_set is not None:
            block.resolution = int(all_set.resolution)
            return block.resolution
    block.resolution = 0
    return 0


def recompute_all_block_resolutions(scene) -> None:
    global _ROSTER_GUARD
    prev = _ROSTER_GUARD
    _ROSTER_GUARD = True
    try:
        for block in scene.mc_pbr_blocks:
            recompute_block_resolution(scene, block)
    finally:
        _ROSTER_GUARD = prev


def _scene_blocks_payload(scene) -> list[dict]:
    result = []
    for block in scene.mc_pbr_blocks:
        bid = block_id_of(block)
        if not bid:
            continue
        result.append(
            {
                "id": bid,
                "mode": "faces" if block.show_faces else "all",
                "all": (block.all_set or "").strip(),
                "translucent": bool(getattr(block, "translucent", False)),
                "faces": {
                    face: (getattr(block, f"{face}_set", "") or "").strip()
                    for face in FACE_SLOTS
                },
            }
        )
    return result


def clear_session():
    _DRAFT_BASELINES.clear()


def save_draft_roster(scene) -> None:
    if _ROSTER_GUARD or scene is None or len(scene.mc_pbr_blocks) == 0:
        return
    try:
        path = library_db_abs(scene)
        baseline = _DRAFT_BASELINES.setdefault((scene.session_uid, path), {})
        changed = [b for b in _scene_blocks_payload(scene) if b != baseline.get(b["id"])]
        if changed:
            db.save_draft_bindings(path, changed)
            for b in changed:
                baseline[b["id"]] = b
                refresh_slots(scene, b["id"])
    except Exception:
        traceback.print_exc()


def replace_material_references(scene, old_name: str, new_name: str) -> bool:
    global _ROSTER_GUARD
    prev = _ROSTER_GUARD
    _ROSTER_GUARD = True
    changed = False
    try:
        for block in scene.mc_pbr_blocks:
            if block.all_set == old_name:
                block.all_set = new_name
                changed = True
            for face in FACE_SLOTS:
                attr = f"{face}_set"
                if getattr(block, attr, "") == old_name:
                    setattr(block, attr, new_name)
                    changed = True
    finally:
        _ROSTER_GUARD = prev
    return changed


def load_roster(scene, *, prefer_game: bool = False) -> tuple[bool, str]:
    """Load official block identities solely from `materials.sqlite` (no custom blocks allowed)."""
    global _ROSTER_GUARD
    if scene is None:
        return False, "没有活动场景"

    from ..ui.models import load_states
    load_states(scene)
    game_path = game_db_abs(scene)
    lib_path = library_db_abs(scene)
    ok, err, entries = db.load_merged_roster(game_path, lib_path, prefer_game=prefer_game)

    current = active_block(scene)
    prev_id = block_id_of(current)

    _ROSTER_GUARD = True
    try:
        scene.mc_pbr_blocks.clear()
        selected = 0
        if ok:
            for entry in entries:
                b = scene.mc_pbr_blocks.add()
                bid = entry["id"]
                b.block_id = bid
                b.name = bid
                b.translucent = bool(entry.get("translucent", False))
                b.show_faces = entry["mode"] == "faces"
                b.all_set = entry["all"]
                faces = entry["faces"]
                for face in FACE_SLOTS:
                    setattr(b, f"{face}_set", faces.get(face, ""))
                validate_block_translucency(scene, b)
                recompute_block_resolution(scene, b)
                if bid == prev_id:
                    selected = len(scene.mc_pbr_blocks) - 1
        scene.mc_pbr_active_block_index = (
            min(selected, len(scene.mc_pbr_blocks) - 1) if len(scene.mc_pbr_blocks) > 0 else 0
        )
    finally:
        _ROSTER_GUARD = False

    _DRAFT_BASELINES[scene.session_uid, lib_path] = {b["id"]: b for b in _scene_blocks_payload(scene)}
    refresh_slots(scene)
    apply_block_preview(scene)
    if not ok:
        scene.mc_pbr_status = err
        return False, err

    bound = sum(1 for b in scene.mc_pbr_blocks if is_block_bound(b))
    msg = f"已从游戏资源库加载 {len(scene.mc_pbr_blocks)} 个方块（已配对 {bound}）"
    scene.mc_pbr_status = msg
    return True, msg


def publish_game_db(scene) -> tuple[bool, str]:
    """Flush in-memory textures to `library.sqlite` and atomically publish bound materials to `materials.sqlite`."""
    from .texture_sets import save_library

    if scene is None:
        return False, "没有活动场景"
    save_library(scene)
    save_draft_roster(scene)
    path, game = library_db_abs(scene), game_db_abs(scene)
    ok, error, merged = db.load_merged_roster(game, path)
    if not ok:
        return False, error
    from ..studio.assets import root_of
    names = {slot.material for obj in scene.objects if obj.mc_model.role == 'PART'
             and root_of(obj) and root_of(obj).mc_model.kind == 'MESH' for slot in obj.material_slots if slot.material}
    used = {item.name for item in scene.mc_pbr_sets if item.material in names}
    ok, msg = db.publish_to_game_db(path, game, merged, mesh_materials=used, from_drafts=True)
    scene.mc_pbr_status = msg
    if ok:
        load_roster(scene, prefer_game=True)
        scene.mc_pbr_status = msg
    return ok, msg


def validate_block_translucency(scene, block) -> bool:
    """Reject binding any material with the opacity channel enabled to a non-translucent block."""
    global _BLOCK_VALIDATION_GUARD
    if block is None or bool(getattr(block, "translucent", False)):
        return True
    prev_guard = _BLOCK_VALIDATION_GUARD
    _BLOCK_VALIDATION_GUARD = True
    rejected = []
    try:
        all_mat = set_by_name(scene, block.all_set)
        if set_has_opacity(all_mat):
            rejected.append(all_mat.name)
            block.all_set = ""
        for face in FACE_SLOTS:
            attr = f"{face}_set"
            face_mat = set_by_name(scene, getattr(block, attr, ""))
            if set_has_opacity(face_mat):
                if face_mat.name not in rejected:
                    rejected.append(face_mat.name)
                setattr(block, attr, "")
    finally:
        _BLOCK_VALIDATION_GUARD = prev_guard
    if rejected:
        bid = block_id_of(block) or block.name
        names = ", ".join(rejected)
        scene.mc_pbr_status = f"拒绝绑定：方块 {bid} 未在游戏中声明为半透明，不能使用带半透明通道的材质（{names}）"
        return False
    return True


def validate_block_resolution(scene, block):
    """All assigned faces of one block must share one resolution."""
    global _BLOCK_VALIDATION_GUARD
    if _BLOCK_VALIDATION_GUARD or _ROSTER_GUARD:
        return
    validate_block_translucency(scene, block)
    _BLOCK_VALIDATION_GUARD = True
    try:
        base = 0
        if not block.show_faces:
            all_set = set_by_name(scene, block.all_set)
            base = int(all_set.resolution) if all_set is not None else 0
        else:
            prev_res = int(block.resolution or 0)
            assigned = [
                set_by_name(scene, getattr(block, f"{face}_set", ""))
                for face in FACE_SLOTS
            ]
            valid_res = [int(s.resolution) for s in assigned if s is not None]
            if prev_res in valid_res:
                base = prev_res
            elif valid_res:
                base = valid_res[0]
        block.resolution = max(0, base)
        if base <= 0 or not block.show_faces:
            return
        for face in FACE_SLOTS:
            attr = f"{face}_set"
            face_set = set_by_name(scene, getattr(block, attr, ""))
            if face_set is not None and int(face_set.resolution) != base:
                setattr(block, attr, "")
                scene.mc_pbr_status = f"分辨率不一致：{face} 面已清空（方块当前为 {base}px）"
    finally:
        _BLOCK_VALIDATION_GUARD = False


def on_block_show_faces_changed(block_item):
    global _BLOCK_MODE_GUARD
    if _BLOCK_MODE_GUARD or _ROSTER_GUARD:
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
                            attr = f"{face}_set"
                            if not getattr(block, attr, ""):
                                setattr(block, attr, block.all_set)
                elif not block.all_set:
                    for face in FACE_SLOTS:
                        value = getattr(block, f"{face}_set", "")
                        if value:
                            block.all_set = value
                            break
                validate_block_resolution(scene, block)
                save_draft_roster(scene)
                if int(scene.mc_pbr_active_block_index) == index:
                    apply_block_preview(scene)
                return
    finally:
        _BLOCK_MODE_GUARD = False


def on_block_face_changed(block_item):
    if _BLOCK_MODE_GUARD or _BLOCK_VALIDATION_GUARD or _ROSTER_GUARD:
        return
    try:
        for scene in bpy.data.scenes:
            for index, block in enumerate(scene.mc_pbr_blocks):
                if same_struct(block, block_item):
                    validate_block_resolution(scene, block)
                    save_draft_roster(scene)
                    if int(scene.mc_pbr_active_block_index) == index:
                        scene.mc_pbr_preview_target = "BLOCK"
                        active = active_set(scene)
                        if is_block_bound(block) and (
                            active is None or not block_uses_set(block, active.name)
                        ):
                            primary = primary_block_set_name(scene, block)
                            if primary and focus_set_by_name(scene, primary, preview_target="BLOCK"):
                                return
                        apply_block_preview(scene)
                    return
    except Exception:
        traceback.print_exc()


def create_material_for_active_block(scene, name: str = "", resolution: int = 16):
    """Create a material in `library.sqlite` and bind it directly to the selected game block."""
    global _BLOCK_MODE_GUARD
    from .texture_sets import create_set

    block = active_block(scene)
    if block is None:
        return None
    bid = block_id_of(block)
    base_name = (name or "").strip() or bid or "material"
    item = create_set(scene, base_name, resolution)
    _BLOCK_MODE_GUARD = True
    try:
        if block.show_faces:
            if block.resolution and block.resolution != int(item.resolution):
                for face in FACE_SLOTS:
                    setattr(block, f"{face}_set", item.name)
            else:
                filled = False
                for face in FACE_SLOTS:
                    attr = f"{face}_set"
                    if not getattr(block, attr, ""):
                        setattr(block, attr, item.name)
                        filled = True
                if not filled:
                    for face in FACE_SLOTS:
                        setattr(block, f"{face}_set", item.name)
        else:
            block.all_set = item.name
        validate_block_resolution(scene, block)
    finally:
        _BLOCK_MODE_GUARD = False
    save_draft_roster(scene)
    scene.mc_pbr_preview_target = "BLOCK"
    apply_active_set(scene)
    scene.mc_pbr_status = f"已为方块 {bid} 创建并绑定材质 {item.name}"
    return item


def clear_block_bindings(scene, index=None) -> bool:
    global _BLOCK_MODE_GUARD
    if len(scene.mc_pbr_blocks) == 0:
        return False
    if index is None:
        index = int(scene.mc_pbr_active_block_index)
    if not (0 <= index < len(scene.mc_pbr_blocks)):
        return False
    block = scene.mc_pbr_blocks[index]
    _BLOCK_MODE_GUARD = True
    try:
        block.show_faces = False
        block.all_set = ""
        for face in FACE_SLOTS:
            setattr(block, f"{face}_set", "")
        block.resolution = 0
    finally:
        _BLOCK_MODE_GUARD = False
    save_draft_roster(scene)
    apply_block_preview(scene)
    scene.mc_pbr_status = f"已清空方块 {block_id_of(block)} 的材质配对"
    return True


def clear_block_face(scene, face: str) -> bool:
    block = active_block(scene)
    if block is None or face not in FACE_SLOTS:
        return False
    setattr(block, f"{face}_set", "")
    validate_block_resolution(scene, block)
    save_draft_roster(scene)
    apply_block_preview(scene)
    return True


def block_all_from_active(scene) -> bool:
    block = active_block(scene)
    active = active_set(scene)
    if block is None or active is None:
        return False
    if not bool(getattr(block, "translucent", False)) and set_has_opacity(active):
        bid = block_id_of(block) or block.name
        scene.mc_pbr_status = f"拒绝绑定：方块 {bid} 未在游戏中声明为半透明，不能绑定半透明材质 {active.name}"
        return False
    block.all_set = active.name
    scene.mc_pbr_preview_target = "BLOCK"
    save_draft_roster(scene)
    apply_block_preview(scene)
    return True
