"""Signed texel relief for the paint cube, face cards, and tiled stage samples."""
from __future__ import annotations

import traceback

import bpy
import numpy as np
from mathutils import Matrix

from ..domain import channels
from ..domain.records import FACE_SLOTS, active_block, active_set, face_material
from ..storage.images import read_pixels
from . import stacks, stage

_TAG = "mc_pbr_relief_generated"
_MASK = "mc_pbr_is_relief"
_UV = np.array(((0, 0), (1, 0), (1, 1), (0, 1)), dtype=np.float32)
_tile_cache = {}
_layout_cache = {}


def _signed_height(image):
    rgba = read_pixels(image) if image else None
    if rgba is None:
        return np.zeros((1, 1), dtype=np.float32)
    delta = np.rint(255 * np.clip(rgba[..., 0], 0, 1)) - 128
    denom = channels.HEIGHT_RANGE_DENOM
    return delta / np.where(delta < 0, np.float32(128 * denom), np.float32(127 * denom))


def _quads(top, joined):
    if not np.any(top):
        top = top[:1, :1]
    h, w = top.shape
    y, x = np.indices((h, w), dtype=np.float32)
    cells = np.stack((x, y), axis=-1)
    pixel = np.array((1 / w, 1 / h), dtype=np.float32)
    uv = (cells[:, :, None] + _UV) * pixel
    yield uv, np.broadcast_to(top[:, :, None], (h, w, 4)), uv

    padded = np.pad(top, 1, mode="wrap")
    neighbors = (
        padded[:-2, 1:-1],
        padded[1:-1, 2:],
        padded[2:, 1:-1],
        padded[1:-1, :-2],
    )
    boundaries = (
        (0, slice(None)),
        (slice(None), -1),
        (-1, slice(None)),
        (slice(None), 0),
    )
    for i, (adjacent, border) in enumerate(zip(neighbors, boundaries)):
        adjacent = adjacent.copy()
        outer = not (joined & (1 << i))
        if outer:
            adjacent[border] = 0
        mask = top > adjacent
        if outer:
            mask[border] = top[border] != 0
        if np.any(mask):
            ends = uv[mask][:, [i, (i + 1) % 4, (i + 1) % 4, i]]
            low, high = adjacent[mask], top[mask]
            yield (
                ends,
                np.stack((low, low, high, high), axis=1),
                (cells[mask][:, None] + 0.25 + _UV * 0.5) * pixel,
            )


def _write_tile_mesh(mesh, height, joined, uv_name):
    points, coords = [], []
    for xy, z, uv in _quads(height, joined):
        points.append(np.column_stack((xy.reshape(-1, 2), z.ravel())))
        coords.append(uv.reshape(-1, 2))
    xyz = np.concatenate(points)
    n = len(xyz)
    if len(mesh.materials) > 0:
        mesh.materials.clear()
    mesh.clear_geometry()
    mesh.vertices.add(n)
    mesh.vertices.foreach_set("co", xyz.ravel())
    mesh.loops.add(n)
    mesh.loops.foreach_set("vertex_index", np.arange(n, dtype=np.int32))
    mesh.polygons.add(n // 4)
    mesh.polygons.foreach_set("loop_start", np.arange(0, n, 4, dtype=np.int32))
    mesh.update(calc_edges=True)
    uv_layer = mesh.uv_layers.get(uv_name) or mesh.uv_layers.new(name=uv_name)
    uv_layer.uv.foreach_set("vector", np.concatenate(coords).ravel())
    mesh.update_tag()


def _find_tagged_tile(tag_key):
    for candidate in bpy.data.objects:
        if (
            candidate.type == "MESH"
            and candidate.get(_TAG)
            and candidate.get("mc_pbr_tile_key") == tag_key
        ):
            if candidate.data is not None:
                return candidate
    return None


def _tile(image, joined, uv_name, pixels):
    img_uid = image.session_uid if image else 0
    img_id = image.name if image else ""
    key = (img_uid, joined, uv_name)
    tag_key = f"{img_id}:{joined}:{uv_name}"
    name, uid, previous = _tile_cache.get(key, ("", 0, None))
    obj = bpy.data.objects.get(name) if name else None
    if obj is not None and (obj.session_uid != uid or obj.type != "MESH" or obj.data is None):
        obj = None
    if obj is None:
        obj = _find_tagged_tile(tag_key)
        previous = None
    height, fingerprint = pixels[image]
    if obj is None or not obj.get(_TAG) or previous != fingerprint:
        if obj is None or not obj.get(_TAG) or obj.data is None:
            mesh = bpy.data.meshes.new("MC Relief Tile Mesh")
            _write_tile_mesh(mesh, height, joined, uv_name)
            obj = bpy.data.objects.new("MC Relief Tile", mesh)
            obj[_TAG] = True
            obj[_MASK] = 1.0
            obj["mc_pbr_tile_key"] = tag_key
        else:
            obj["mc_pbr_tile_key"] = tag_key
            _write_tile_mesh(obj.data, height, joined, uv_name)
            obj.update_tag(refresh={"DATA"})
        _tile_cache[key] = obj.name, obj.session_uid, fingerprint
    return obj


def _layout(obj):
    mesh = obj.data
    uv = mesh.uv_layers.active
    if uv is None:
        return []
    entries, owners = [], {}
    for face in mesh.polygons:
        if len(face.vertices) != 4:
            return []
        loops = sorted(
            face.loop_indices,
            key=lambda i: (round(uv.uv[i].vector.y, 4), round(uv.uv[i].vector.x, 4)),
        )
        ids = [mesh.loops[loops[k]].vertex_index for k in (0, 1, 3, 2)]
        a, b, _, d = [mesh.vertices[i].co for i in ids]
        u, v = b - a, d - a
        rotation = Matrix((u.normalized(), v.normalized(), face.normal)).transposed().to_euler()
        edges = [tuple(sorted((ids[k], ids[(k + 1) % 4]))) for k in range(4)]
        for edge in edges:
            owners.setdefault(edge, []).append(face)
        entries.append((face, edges, (tuple(a), tuple(rotation), (u.length, v.length, u.length))))
    result = []
    for face, edges, transform in entries:
        joined = sum(
            1 << i
            for i, edge in enumerate(edges)
            if any(
                f.index != face.index
                and f.normal.dot(face.normal) > 0.999
                and f.material_index == face.material_index
                for f in owners[edge]
            )
        )
        result.append((face.material_index, joined, transform))
    return result


def _modifier(obj):
    return next(
        (
            m
            for m in obj.modifiers
            if m.type == "NODES"
            and ((m.node_group and m.node_group.get(_TAG)) or m.name == "MC · 像素浮雕")
        ),
        None,
    )


def _disable(obj):
    mod = _modifier(obj)
    if mod and mod.show_viewport:
        mod.show_viewport = False
    if obj.get(_MASK):
        obj[_MASK] = 0.0
    _layout_cache.pop(obj.session_uid, None)


def _destroy(obj):
    mod = _modifier(obj)
    if mod:
        tree = mod.node_group
        obj.modifiers.remove(mod)
        if tree and not tree.users:
            bpy.data.node_groups.remove(tree)
    if _MASK in obj:
        del obj[_MASK]
    _layout_cache.pop(obj.session_uid, None)


def _tree_sources_valid(tree) -> bool:
    if tree is None:
        return False
    has_source = False
    has_set_mat = False
    for node in tree.nodes:
        if node.bl_idname == "GeometryNodeSetMaterial":
            has_set_mat = True
        elif node.bl_idname == "GeometryNodeObjectInfo":
            has_source = True
            target = node.inputs["Object"].default_value
            if target is None or target.type != "MESH" or target.data is None:
                return False
    return has_source and has_set_mat


def _ensure_tree_sockets(tree):
    has_in = any(getattr(item, "in_out", "") == "INPUT" for item in tree.interface.items_tree)
    has_out = any(getattr(item, "in_out", "") == "OUTPUT" for item in tree.interface.items_tree)
    if not has_in:
        tree.interface.new_socket(
            name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"
        )
    if not has_out:
        tree.interface.new_socket(
            name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"
        )


def _apply(obj, image_by_slot, pixels, realize):
    if not any(image_by_slot):
        _disable(obj)
        return
    mesh = obj.data
    mats = list(mesh.materials)
    if not mats or not mesh.uv_layers.active or any(m is None for m in mats):
        _disable(obj)
        return
    bindings = tuple(
        (m.session_uid, img.session_uid if img else 0)
        for m, img in zip(mats, image_by_slot)
    )
    key = (
        mesh.session_uid,
        mesh.uv_layers.active.name,
        bindings,
        tuple(p.material_index for p in mesh.polygons),
    )
    mod = _modifier(obj)
    cached = _layout_cache.get(obj.session_uid)
    if (
        cached
        and mod
        and mod.node_group
        and cached[0] == key
        and cached[1] == mod.node_group.session_uid
        and _tree_sources_valid(mod.node_group)
    ):
        for slot, joined in cached[2]:
            _tile(image_by_slot[slot], joined, key[1], pixels)
        if not mod.show_viewport:
            mod.show_viewport = True
        if obj.get(_MASK) != 1.0:
            obj[_MASK] = 1.0
        return
    layout = _layout(obj)
    if not layout:
        _disable(obj)
        return
    tree = mod.node_group if (mod and mod.node_group and mod.node_group.get(_TAG)) else None
    if tree is None:
        tree_name = "MC Relief · " + obj.name
        existing = bpy.data.node_groups.get(tree_name)
        if (
            existing is not None
            and existing.bl_idname == "GeometryNodeTree"
            and existing.get(_TAG)
        ):
            tree = existing
        else:
            tree = bpy.data.node_groups.new(tree_name, "GeometryNodeTree")
            tree[_TAG] = True
    _ensure_tree_sockets(tree)
    nodes, link = tree.nodes, tree.links.new
    nodes.clear()
    join = nodes.new("GeometryNodeJoinGeometry")
    prototypes = {}
    for slot, joined, transform in layout:
        pair = (slot, joined)
        if pair not in prototypes:
            source = nodes.new("GeometryNodeObjectInfo")
            source.inputs["Object"].default_value = _tile(
                image_by_slot[slot], joined, key[1], pixels
            )
            source.inputs["As Instance"].default_value = False
            set_mat = nodes.new("GeometryNodeSetMaterial")
            set_mat.inputs["Material"].default_value = mats[slot]
            link(source.outputs["Geometry"], set_mat.inputs["Geometry"])
            to_inst = nodes.new("GeometryNodeGeometryToInstance")
            link(set_mat.outputs["Geometry"], to_inst.inputs[0])
            prototypes[pair] = to_inst
        place = nodes.new("GeometryNodeTransform")
        link(prototypes[pair].outputs[0], place.inputs["Geometry"])
        for socket, value in zip(("Translation", "Rotation", "Scale"), transform):
            place.inputs[socket].default_value = value
        link(place.outputs["Geometry"], join.inputs["Geometry"])
    geometry = join.outputs["Geometry"]
    if realize:
        actual = nodes.new("GeometryNodeRealizeInstances")
        link(geometry, actual.inputs[0])
        geometry = actual.outputs[0]
    link(geometry, nodes.new("NodeGroupOutput").inputs["Geometry"])
    if not mod:
        mod = obj.modifiers.new("MC · 像素浮雕", "NODES")
    if mod.node_group != tree:
        mod.node_group = tree
    if not mod.show_viewport:
        mod.show_viewport = True
    if mod.show_render:
        mod.show_render = False
    obj[_MASK] = 1.0
    _layout_cache[obj.session_uid] = key, tree.session_uid, tuple(prototypes)


def _prune_tiles():
    for obj in list(bpy.data.objects):
        if obj.get(_TAG):
            mesh = obj.data
            bpy.data.objects.remove(obj)
            if mesh and not mesh.users:
                bpy.data.meshes.remove(mesh)


def cleanup_unused_tiles():
    """Prune unreferenced relief tiles only on file load (before undo history begins)."""
    for obj in list(bpy.data.objects):
        if obj.get(_TAG) and obj.users == 0:
            mesh = obj.data
            bpy.data.objects.remove(obj)
            if mesh and not mesh.users:
                bpy.data.meshes.remove(mesh)


def invalidate_caches():
    _tile_cache.clear()
    _layout_cache.clear()


def sync(scene):
    if scene is None:
        return
    stage.remove_legacy_relief(scene)
    cube, block = stage.preview_cube(scene), active_block(scene)
    if cube is None:
        return
    preview_set_only = (
        block is None or getattr(scene, "mc_pbr_preview_target", "BLOCK") == "SET"
    )
    face_images = []
    for face in FACE_SLOTS:
        item = active_set(scene) if preview_set_only else face_material(scene, block, face)
        face_images.append(item.height if item and item.use_height else None)
    targets = [(cube, face_images, True)]
    targets.extend(
        (stage.face_plane(scene, face), [img], True)
        for face, img in zip(FACE_SLOTS, face_images)
    )
    targets.extend(
        (stage.stack_object(scene, k), face_images, False)
        for k, _, _ in stacks.LAYOUTS
    )
    pixels = {}
    if scene.mc_pbr_relief:
        for img in set([None] + face_images):
            values = _signed_height(img)
            pixels[img] = values, (values.shape, hash(values.tobytes()))
    for obj, images, realize in targets:
        if obj and scene.mc_pbr_relief and len(images) == len(obj.data.materials):
            _apply(obj, images, pixels, realize)
        elif obj:
            _disable(obj)


def _has_running_modal_operators(wm) -> bool:
    for win in wm.windows:
        if len(getattr(win, "modal_operators", ())) > 0:
            return True
    return False


def _tick():
    try:
        wm = getattr(bpy.context, "window_manager", None)
        if wm is None or _has_running_modal_operators(wm):
            return 0.25
        for scene in {w.scene for w in wm.windows if w.scene is not None}:
            cube = stage.preview_cube(scene)
            if scene.mc_pbr_relief or bool(cube and cube.get(_MASK)):
                sync(scene)
    except Exception:
        traceback.print_exc()
    return 0.25


def register():
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.25, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    for obj in list(bpy.data.objects):
        if obj.type == "MESH" and _modifier(obj):
            _destroy(obj)
    _prune_tiles()
    invalidate_caches()
