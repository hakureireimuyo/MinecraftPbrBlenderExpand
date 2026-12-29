"""Blender loop UVs and material slots for mesh models."""
from __future__ import annotations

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
    from .assets import root_of
    root = root_of(obj)
    if root.mc_model.kind == 'CUBE':
        root.mc_model.kind = 'MESH'
    if context.mode == 'EDIT_MESH':
        for f in bm.faces:
            if f.select:
                f.material_index = index
        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
    else:
        for face in mesh.polygons:
            face.material_index = index


STARTERS = {
    'timber': (146, 94, 56),
    'torch': (129, 79, 42), 'stone_slab': (124, 124, 126), 'brick': (151, 124, 101),
    'soot': (61, 51, 48), 'embers': (247, 104, 33), 'iron': (104, 126, 144),
}


def starter_material(scene, name):
    """Seed editable channels only when neither the studio nor game has this material."""
    import numpy as np

    from ..domain import texture_sets
    from ..storage.images import write_pixels
    item = texture_sets.create_set(scene, name, 16)
    pixels = np.ones((16, 16, 4), dtype=np.float32)
    pixels[:, :, :3] = np.array(STARTERS[name]) / 255
    if name == 'torch':
        pixels[12:, :, :3] = np.array((255, 188, 75)) / 255
    write_pixels(item.albedo, pixels)
    if name in ('torch', 'embers'):
        item.use_emissive = True
        pixels[:, :, :3] = .8 if name == 'embers' else 0
        if name == 'torch':
            pixels[12:, :, :3] = 1
        write_pixels(item.emissive, pixels)
    texture_sets.save_library(scene)
    return item


def ensure_materials(scene, model):
    _ensure_named(scene, models.material_names({'model': model}))


def template_material(scene, name):
    _ensure_named(scene, {name})
    return records.set_by_name(scene, name)


def _ensure_named(scene, names):
    missing = names - {item.name for item in scene.mc_pbr_sets}
    if not missing:
        return
    from pathlib import Path

    from ..domain import texture_sets
    path = records.library_db_abs(scene)
    game = records.game_db_abs(scene)
    texture_sets.save_library(scene)
    existing = {m['name'] for m in db.load_library_materials(path)}
    needed = missing - existing
    if needed and Path(game).is_file():
        from ..storage import pack
        with pack.open_pack(game) as conn:
            published = {name for name in needed if conn.execute(
                'SELECT 1 FROM sqlar WHERE name=?', (f'textures/{name}/basecolor.png',)).fetchone()}
        if published:
            raise ValueError(f'游戏包已有材质 {sorted(published)}，请加载匹配的母库，避免用起始色覆盖已发布贴图')
    unknown = needed - STARTERS.keys()
    if unknown:
        raise ValueError(f'缺少网格 PBR 材质 {sorted(unknown)}，请加载对应的资产库')
    if missing & existing:
        texture_sets.load_library(scene)
    for name in sorted(needed):
        starter_material(scene, name)


def build(mesh, part, to_blender, material_for):
    vertices, faces, indices = [], [], {}
    center = to_blender(part.pivot)
    for tri in part.triangles:
        face = []
        for v in tri.corners:
            pos = v[:3]
            if pos not in indices:
                indices[pos] = len(vertices)
                vertices.append(to_blender(pos) - center)
            face.append(indices[pos])
        faces.append(face)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    uv = mesh.uv_layers.new(name='MC UV')
    slots = {}
    for face, tri in zip(mesh.polygons, part.triangles):
        if tri.material not in slots:
            slots[tri.material] = len(slots)
            mesh.materials.append(material_for(tri.material))
        face.material_index = slots[tri.material]
        for index, v in zip(face.loop_indices, tri.corners):
            uv.data[index].uv = (v[3], 1 - v[4])
    return center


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
    return models.Node(obj.mc_model.part_id, to_game(transform.translation), tuple(triangles))
