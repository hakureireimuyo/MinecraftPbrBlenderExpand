"""Blender loop UVs and material slots for non-box model parts."""
from __future__ import annotations

from math import ceil, floor

import bpy
import bmesh

from ..domain import models, records
from ..storage import db
from . import materials


def assign(context):
    obj = context.active_object
    item = records.active_set(context.scene)
    if not obj or obj.mc_model.role != 'PART' or obj.type != 'MESH' or not item:
        raise ValueError('请先选中部件并激活一套 PBR 材质')
    if context.mode not in ('OBJECT', 'EDIT_MESH'):
        raise ValueError('请切换到物体或网格编辑模式')
    if obj.data.users > 1:
        if context.mode != 'OBJECT':
            raise ValueError('此网格被多个对象共用，请先在物体模式创建单用户副本')
        obj.data = obj.data.copy()
    mat = materials.ensure_set_material(item)
    mesh = obj.data
    if context.mode == 'EDIT_MESH':
        bm = bmesh.from_edit_mesh(mesh)
        if not any(f.select for f in bm.faces):
            raise ValueError('请先在编辑模式中选择要赋予材质的面')
    index = next((i for i, slot in enumerate(obj.material_slots) if slot.material == mat), None)
    if index is None:
        index = len(mesh.materials)
        mesh.materials.append(mat)
    obj.active_material_index = index
    obj.mc_model.mapping = 'UV'
    if context.mode == 'EDIT_MESH':
        for f in bm.faces:
            if f.select:
                f.material_index = index
        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
    else:
        for face in mesh.polygons:
            face.material_index = index


def ensure_materials(scene, model):
    names = models.material_names({'model': model})
    missing = names - {item.name for item in scene.mc_pbr_sets}
    if not missing:
        return
    from ..domain import texture_sets
    source = {m['name']: m for m in db.load_library_materials(records.game_db_abs(scene))}
    if missing - source.keys():
        raise ValueError(f'缺少网格 PBR 材质 {sorted(missing - source.keys())}，请加载对应的资产库')
    texture_sets.save_library(scene)
    path = records.library_db_abs(scene)
    existing = {m['name'] for m in db.load_library_materials(path)}
    db.upsert_library_materials(path, [source[name] for name in sorted(missing - existing)])
    texture_sets.load_library(scene)


def build(scene, part, to_blender):
    vertices, faces, indices = [], [], {}
    center = to_blender(models.center(part.bounds))
    for tri in part.triangles:
        face = []
        for v in tri.corners:
            pos = v[:3]
            if pos not in indices:
                indices[pos] = len(vertices)
                vertices.append(to_blender(pos) - center)
            face.append(indices[pos])
        faces.append(face)
    mesh = bpy.data.meshes.new(part.name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    uv = mesh.uv_layers.new(name='MC UV')
    slots = {}
    for face, tri in zip(mesh.polygons, part.triangles):
        if tri.material not in slots:
            slots[tri.material] = len(slots)
            mesh.materials.append(materials.ensure_set_material(records.set_by_name(scene, tri.material)))
        face.material_index = slots[tri.material]
        for index, v in zip(face.loop_indices, tri.corners):
            uv.data[index].uv = (v[3], 1 - v[4])
    return mesh, center


def _enclosure(triangles, cells):
    points = [c for t in triangles for c in t.corners]
    low, high = [], []
    for i, limit in enumerate(cells):
        values = [v[i] * 16 for v in points]
        lo = min(floor(min(values)), limit * 16 - 1)
        low.append(lo)
        high.append(max(lo + 1, ceil(max(values))))
    return (*low, *high)


def extract(scene, root, obj, graph, to_game):
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.data
    if not mesh.uv_layers.active:
        raise ValueError(f'{obj.name} 缺少 UV，请先使用 Blender 展开 UV')
    uv = mesh.uv_layers.active.data
    mesh.calc_loop_triangles()
    if not 1 <= len(mesh.loop_triangles) <= 2048:
        raise ValueError(f'{obj.name} 需要 1–2048 个三角形')
    transform = root.matrix_world.inverted() @ evaluated.matrix_world
    reverse = transform.to_3x3().determinant() < 0
    pbr = {item.material: item.name for item in scene.mc_pbr_sets if item.material}
    cells = root.mc_model.cells
    triangles = []
    for tri in mesh.loop_triangles:
        slot = tri.material_index
        mat = evaluated.material_slots[slot].material if slot < len(evaluated.material_slots) else None
        original = mat.original if mat else None
        if original not in pbr:
            raise ValueError(f'{obj.name} 第 {tri.polygon_index + 1} 面未分配本资产库的 PBR 材质')
        corners = []
        for loop_index in (reversed(tri.loops) if reverse else tri.loops):
            pos = mesh.vertices[mesh.loops[loop_index].vertex_index].co
            xyz = to_game(transform @ pos)
            # Suppress only floating point drift at cell boundaries after world transforms.
            xyz = tuple(0. if abs(x) < 1e-6 else float(n) if abs(x - n) < 1e-6 else x
                        for x, n in zip(xyz, cells))
            u, v = uv[loop_index].uv
            corners.append((*xyz, u, 1. - v))
        triangles.append(models.Triangle(pbr[original], tuple(corners)))
    return _enclosure(triangles, cells), tuple(triangles)
