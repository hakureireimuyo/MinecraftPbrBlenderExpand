"""Signed texel relief for the paint cube, face cards and tiled stage samples."""
import traceback

import bpy
import numpy as np
from mathutils import Matrix

from . import stacks, studio
from .images import read_pixels
from .records import FACE_SLOTS, active_block, active_set, face_material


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
    return delta / np.where(delta < 0, np.float32(128 * 16), np.float32(127 * 16))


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
    neighbors = (padded[:-2, 1:-1], padded[1:-1, 2:],
                 padded[2:, 1:-1], padded[1:-1, :-2])
    boundaries = ((0, slice(None)), (slice(None), -1), (-1, slice(None)), (slice(None), 0))
    for i, (adjacent, border) in enumerate(zip(neighbors, boundaries)):
        adjacent = adjacent.copy()
        outer = not (joined & (1 << i))
        if outer:
            adjacent[border] = 0
        mask = top > adjacent
        if outer:
            # Close recessed perimeter pixels to the original edge as well.
            mask[border] = top[border] != 0
        if np.any(mask):
            ends = uv[mask][:, [i, (i + 1) % 4, (i + 1) % 4, i]]
            low, high = adjacent[mask], top[mask]
            yield ends, np.stack((low, low, high, high), axis=1), (cells[mask][:, None] + 0.25 + _UV * 0.5) * pixel


def _tile_mesh(height, joined, material, uv_name):
    points, coords = [], []
    for xy, z, uv in _quads(height, joined):
        points.append(np.column_stack((xy.reshape(-1, 2), z.ravel())))
        coords.append(uv.reshape(-1, 2))
    xyz = np.concatenate(points)
    n = len(xyz)
    mesh = bpy.data.meshes.new("MC Relief · " + material.name)
    mesh.vertices.add(n)
    mesh.vertices.foreach_set("co", xyz.ravel())
    mesh.loops.add(n)
    mesh.loops.foreach_set("vertex_index", np.arange(n, dtype=np.int32))
    mesh.polygons.add(n // 4)
    mesh.polygons.foreach_set("loop_start", np.arange(0, n, 4, dtype=np.int32))
    mesh.materials.append(material)
    mesh.update(calc_edges=True)
    mesh.uv_layers.new(name=uv_name).uv.foreach_set("vector", np.concatenate(coords).ravel())
    return mesh


def _tile(material, image, joined, uv_name, pixels):
    key = (material.session_uid, image.session_uid if image else 0, joined, uv_name)
    name, uid, previous = _tile_cache.get(key, ("", 0, None))
    obj = bpy.data.objects.get(name)
    if obj and obj.session_uid != uid:
        obj = None
    height, fingerprint = pixels[image]
    if obj is None or not obj.get(_TAG) or previous != fingerprint:
        mesh = _tile_mesh(height, joined, material, uv_name)
        if not obj or not obj.get(_TAG):
            # Unlinked prototype, referenced by nodes only; never an extra scene object.
            obj = bpy.data.objects.new("MC Relief Tile", mesh)
            obj[_TAG] = True
            obj[_MASK] = 1.0
        else:
            old = obj.data
            obj.data = mesh
            if not old.users:
                bpy.data.meshes.remove(old)
        _tile_cache[key] = obj.name, obj.session_uid, fingerprint
    return obj


def _layout(obj):
    mesh = obj.data
    uv = mesh.uv_layers.active
    if uv is None:
        return []
    # Orient each prototype by the authored UVs, not by a world-axis guess.
    entries, owners = [], {}
    for face in mesh.polygons:
        if len(face.vertices) != 4:
            return []
        loops = sorted(face.loop_indices, key=lambda i: (
            round(uv.uv[i].vector.y, 4), round(uv.uv[i].vector.x, 4)))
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
        joined = sum(1 << i for i, edge in enumerate(edges) if any(
            f.index != face.index and f.normal.dot(face.normal) > 0.999
            and f.material_index == face.material_index for f in owners[edge]))
        result.append((face.material_index, joined, transform))
    return result


def _modifier(obj):
    return next((m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get(_TAG)), None)


def _remove(obj):
    mod = _modifier(obj)
    if mod:
        tree = mod.node_group
        obj.modifiers.remove(mod)
        if not tree.users:
            bpy.data.node_groups.remove(tree)
    if _MASK in obj:
        del obj[_MASK]
    _layout_cache.pop(obj.session_uid, None)


def _apply(obj, image_by_slot, pixels, realize):
    if not any(image_by_slot):
        _remove(obj)
        return
    mesh = obj.data
    mats = list(mesh.materials)
    if not mats or not mesh.uv_layers.active or any(m is None for m in mats):
        _remove(obj)
        return
    bindings = tuple((m.session_uid, img.session_uid if img else 0) for m, img in zip(mats, image_by_slot))
    key = (mesh.session_uid, mesh.uv_layers.active.name, bindings, tuple(p.material_index for p in mesh.polygons))
    mod = _modifier(obj)
    cached = _layout_cache.get(obj.session_uid)
    if cached and mod and cached[0] == key and cached[1] == mod.node_group.session_uid:
        for slot, joined in cached[2]:
            _tile(mats[slot], image_by_slot[slot], joined, key[1], pixels)
        return
    layout = _layout(obj)
    if not layout:
        _remove(obj)
        return
    tree = bpy.data.node_groups.new("MC Relief · " + obj.name, "GeometryNodeTree")
    tree[_TAG] = True
    tree.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    nodes, link = tree.nodes, tree.links.new
    join = nodes.new("GeometryNodeJoinGeometry")
    prototypes = {}
    for slot, joined, transform in layout:
        pair = (slot, joined)
        if pair not in prototypes:
            source = nodes.new("GeometryNodeObjectInfo")
            source.inputs["Object"].default_value = _tile(mats[slot], image_by_slot[slot], joined, key[1], pixels)
            source.inputs["As Instance"].default_value = True
            prototypes[pair] = source
        place = nodes.new("GeometryNodeTransform")
        link(prototypes[pair].outputs["Geometry"], place.inputs["Geometry"])
        for socket, value in zip(("Translation", "Rotation", "Scale"), transform):
            place.inputs[socket].default_value = value
        link(place.outputs["Geometry"], join.inputs["Geometry"])
    geometry = join.outputs["Geometry"]
    if realize:
        actual = nodes.new("GeometryNodeRealizeInstances")
        link(geometry, actual.inputs[0])
        geometry = actual.outputs[0]
    link(geometry, nodes.new("NodeGroupOutput").inputs["Geometry"])
    old = mod.node_group if mod else None
    if not mod:
        mod = obj.modifiers.new("MC · 像素浮雕", "NODES")
    mod.node_group = tree
    mod.show_render = False
    if old and not old.users:
        bpy.data.node_groups.remove(old)
    obj[_MASK] = 1.0
    _layout_cache[obj.session_uid] = key, tree.session_uid, tuple(prototypes)


def _prune_tiles():
    for obj in list(bpy.data.objects):
        if obj.get(_TAG) and not obj.users:
            mesh = obj.data
            bpy.data.objects.remove(obj)
            if not mesh.users:
                bpy.data.meshes.remove(mesh)


def sync(scene):
    studio.remove_legacy_relief(scene)
    cube, block = studio.preview_cube(scene), active_block(scene)
    if cube is None:
        return
    face_images = []
    for face in FACE_SLOTS:
        item = (face_material(scene, block, face) or active_set(scene)) if block else None
        face_images.append(item.height if item and item.use_height else None)
    targets = [(cube, face_images, True)]
    targets.extend((studio.face_plane(scene, face), [img], True) for face, img in zip(FACE_SLOTS, face_images))
    targets.extend((studio.stack_object(scene, k), face_images, False) for k, _, _ in stacks.LAYOUTS)
    pixels = {}
    if scene.mc_pbr_relief:
        for img in set([None] + face_images):
            values = _signed_height(img)
            pixels[img] = values, (values.shape, hash(values.tobytes()))
    for obj, images, realize in targets:
        if obj and scene.mc_pbr_relief and len(images) == len(obj.data.materials):
            _apply(obj, images, pixels, realize)
        elif obj:
            _remove(obj)
    _prune_tiles()


def _tick():
    try:
        for scene in {w.scene for w in bpy.context.window_manager.windows}:
            cube = studio.preview_cube(scene)
            if scene.mc_pbr_relief or (cube and cube.get(_MASK)):
                sync(scene)
    except Exception:
        traceback.print_exc()
    return 0.3


def register():
    bpy.app.timers.register(_tick, first_interval=0.3, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    for obj in list(bpy.data.objects):
        if obj.type == "MESH" and _modifier(obj):
            _remove(obj)
    _prune_tiles()
    _tile_cache.clear()
    _layout_cache.clear()
