"""Bind active blocks, face overrides, and channels to the preview stage and Image Editor."""
from __future__ import annotations

import traceback
from contextlib import contextmanager

import bpy

from ..domain import channels
from ..domain.records import (
    FACE_SLOTS,
    active_block,
    active_channel_key,
    active_set,
    block_uses_set,
    channel_enabled,
    face_material,
    is_block_bound,
    primary_block_set_name,
)
from . import stacks
from .materials import build_set_material, ensure_set_material, missing_material
from .stage import face_plane, preview_cube, stack_object

_UPDATE_GUARD = False


@contextmanager
def restoring_selection():
    """Restoring an RNA list index is not a user click on that row."""
    global _UPDATE_GUARD
    previous = _UPDATE_GUARD
    _UPDATE_GUARD = True
    try:
        yield
    finally:
        _UPDATE_GUARD = previous


def apply_cube_material(item):
    cube = preview_cube(item.id_data if item is not None else bpy.context.scene)
    if cube is None or cube.type != "MESH":
        return
    material = ensure_set_material(item)
    cube.data.materials.clear()
    if material is not None:
        cube.data.materials.append(material)
    for poly in cube.data.polygons:
        poly.material_index = 0


def apply_block_preview(scene):
    """Assign block face materials (or the active standalone material) to the preview stage."""
    if preview_cube(scene) is None:
        return
    active = active_set(scene)
    block = active_block(scene)
    active_material = ensure_set_material(active) if active is not None else None
    missing = missing_material()
    preview_set_only = (
        block is None or getattr(scene, "mc_pbr_preview_target", "BLOCK") == "SET"
    )
    face_materials = []

    for face in FACE_SLOTS:
        if preview_set_only:
            substitute = active_material or missing
        else:
            face_set = face_material(scene, block, face)
            material = ensure_set_material(face_set) if face_set is not None else None
            substitute = material or missing
        face_materials.append(substitute)
        plane = face_plane(scene, face)
        if plane is not None and plane.type == "MESH":
            plane.data.materials.clear()
            plane.data.materials.append(substitute)

    cube = preview_cube(scene)
    if cube is None or cube.type != "MESH":
        return
    _assign_block_faces(cube.data, face_materials)
    for layout, _, _offset in stacks.LAYOUTS:
        obj = stack_object(scene, layout)
        if obj:
            _assign_block_faces(obj.data, face_materials)
    if getattr(scene, "mc_pbr_relief", False) or cube.get("mc_pbr_is_relief"):
        from . import relief

        relief.sync(scene)


def _assign_block_faces(mesh, face_materials, transform=None):
    if len(mesh.materials) != len(face_materials):
        mesh.materials.clear()
        for material in face_materials:
            mesh.materials.append(material)
    else:
        for index, material in enumerate(face_materials):
            if mesh.materials[index] != material:
                mesh.materials[index] = material
    index_by_face = {face: index for index, face in enumerate(FACE_SLOTS)}
    for poly in mesh.polygons:
        normal = (transform @ poly.normal).normalized() if transform is not None else poly.normal
        if normal.z > 0.5:
            face = "top"
        elif normal.z < -0.5:
            face = "bottom"
        elif normal.y > 0.5:
            face = "back"
        elif normal.y < -0.5:
            face = "front"
        elif normal.x > 0.5:
            face = "right"
        else:
            face = "left"
        poly.material_index = index_by_face[face]


def set_canvas_image(scene, image):
    canvas = scene.objects.get("MC_Canvas")
    if canvas is None:
        return
    material = canvas.data.materials[0] if canvas.data.materials else None
    if material is None:
        material = bpy.data.materials.new("MC_Canvas")
        material.use_nodes = True
        canvas.data.materials.append(material)
    if not material.use_nodes:
        material.use_nodes = True
    nodes = material.node_tree.nodes
    node = nodes.get("MC_CanvasImage")
    if node is None:
        node = next((n for n in nodes if n.type == "TEX_IMAGE"), None)
    if node is None:
        nodes.clear()
        output = nodes.new("ShaderNodeOutputMaterial")
        output.location = (400, 0)
        emission = nodes.new("ShaderNodeEmission")
        emission.location = (150, 0)
        node = nodes.new("ShaderNodeTexImage")
        node.location = (-200, 0)
        node.name = "MC_CanvasImage"
        node.label = "MC Canvas Image"
        material.node_tree.links.new(node.outputs["Color"], emission.inputs["Color"])
        material.node_tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    node.image = image
    node.interpolation = "Closest"
    node.extension = "REPEAT"
    nodes.active = node


def set_image_editor(image) -> bool:
    if image is None:
        return False
    screen = getattr(bpy.context, "screen", None)
    if not screen:
        return False
    for area in screen.areas:
        if area.type != "IMAGE_EDITOR":
            continue
        space = area.spaces.active
        if space.use_image_pin:
            continue
        if space.image is not None and not any(
            getattr(item, key, None) == space.image for item in bpy.context.scene.mc_pbr_sets
            for key in channels.CHANNEL_KEYS
        ):
            continue
        space.image = image
        space.mode = "PAINT"
        area.tag_redraw()
        return True
    return False


def apply_active_set(scene):
    item = active_set(scene)
    if item is None:
        apply_block_preview(scene)
        return None
    build_set_material(item)
    apply_block_preview(scene)
    return item


def apply_channel(scene, set_editor: bool = True):
    item = active_set(scene)
    if item is None:
        return False
    key = active_channel_key(scene)
    if not channel_enabled(item, key) or getattr(item, key, None) is None:
        # Never leave the previous material's paintable image under the new label.
        key = "albedo"
        with restoring_selection():
            scene.mc_pbr_active_channel = key
    image = getattr(item, key, None)
    if image is None:
        return False
    material = item.material
    if material and material.node_tree:
        nodes = material.node_tree.nodes
        node = next((n for n in nodes if n.type == 'TEX_IMAGE' and n.image == image), None)
        if node is None:
            # Height and painted normals can both be enabled while only one feeds the shader.
            node = nodes.new('ShaderNodeTexImage')
            node.name = 'MC_Paint_' + key
            node.location = (-1500, -3200)
            node.image = image
            node.interpolation = 'Closest'
        if node:
            nodes.active = node
            node.select = True
    if set_editor and scene == bpy.context.scene:
        return set_image_editor(image)
    return False


def paint_channel(scene, key: str) -> bool:
    if key not in channels.CHANNEL_KEYS:
        return False
    with restoring_selection():
        scene.mc_pbr_active_channel = key
    return apply_channel(scene, set_editor=True)


def _select_material(scene, preview_target=None):
    if preview_target is None:
        active = active_set(scene)
        block = active_block(scene)
        preview_target = "BLOCK" if active and block_uses_set(block, active.name) else "SET"
    scene.mc_pbr_preview_target = preview_target
    apply_active_set(scene)
    apply_channel(scene)


def focus_set_by_name(scene, set_name: str, *, preview_target: str | None = None) -> bool:
    if scene is None or not set_name:
        return False
    idx = next((i for i, s in enumerate(scene.mc_pbr_sets) if s.name == set_name), -1)
    if idx < 0:
        return False
    with restoring_selection():
        if int(scene.mc_pbr_active_index) != idx:
            scene.mc_pbr_active_index = idx
        _select_material(scene, preview_target)
    return True


def on_active_index_changed(scene):
    if _UPDATE_GUARD:
        return
    try:
        with restoring_selection():
            _select_material(scene)
    except Exception:
        traceback.print_exc()


def on_active_channel_changed(scene):
    if _UPDATE_GUARD:
        return
    try:
        with restoring_selection():
            apply_channel(scene)
    except Exception:
        traceback.print_exc()


def on_active_block_changed(scene):
    if _UPDATE_GUARD:
        return
    try:
        scene.mc_pbr_preview_target = "BLOCK"
        block = active_block(scene)
        active = active_set(scene)
        if block is not None and is_block_bound(block):
            if active is None or not block_uses_set(block, active.name):
                primary = primary_block_set_name(scene, block)
                if primary and focus_set_by_name(scene, primary, preview_target="BLOCK"):
                    return
        apply_block_preview(scene)
    except Exception:
        traceback.print_exc()
