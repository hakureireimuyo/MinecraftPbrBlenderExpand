"""Native Blender collections, meshes and lights. Only explicitly marked objects are published."""
from __future__ import annotations

from itertools import product
from math import pi
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from ..domain import models, records
from . import materials, mesh_uv, preview

UNIT = 2.0  # Blender's untouched default cube is exactly one game cell.
WATTS = 100.0
BOX_ROLES = {"COLLISION", "SELECTION", "HIT", "HURT", "TRIGGER"}
COLORS = {"COLLISION": (1, .32, .07, 1), "SELECTION": (.05, .68, 1, 1),
          "HIT": (1, .1, .3, 1), "HURT": (.8, .4, 1, 1), "TRIGGER": (.2, .9, .25, 1)}
FACES = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (4, 7, 3, 0), (4, 5, 6, 7), (3, 2, 1, 0)]


def to_game(co):
    return tuple(.5 + v / UNIT for v in (co.x, co.z, -co.y))


def to_blender(co):
    x, y, z = co
    return Vector((x - .5, .5 - z, y - .5)) * UNIT


def root_of(obj):
    if not obj:
        return None
    if obj.mc_model.role == 'INSTANCE':
        return obj.mc_model.owner
    while obj and obj.mc_model.role != 'NONE':
        if obj.mc_model.role == 'ROOT':
            return obj
        obj = obj.parent
    return None


def roots(scene):
    return [o for o in scene.objects if o.mc_model.role == 'ROOT']


def members(root):
    return sorted((o for o in root.children_recursive
                   if o.mc_model.role != 'NONE' and root_of(o) == root),
                  key=lambda o: (o.mc_model.order, o.mc_model.part_id, o.name))


def activate(context, obj):
    for selected in context.selected_objects:
        selected.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    root = root_of(obj)
    if context.scene.mc_model_root != root:
        context.scene.mc_model_root = root


def _new(collection, name, data=None):
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    return obj


def _bind(obj, owner, role, *, bone="", keep_world=False):
    world = obj.matrix_world.copy()
    obj.parent = owner
    obj.parent_type = 'BONE' if bone else 'OBJECT'
    obj.parent_bone = bone
    obj.matrix_parent_inverse = Matrix.Identity(4)
    if keep_world:
        if bone:
            bpy.context.view_layer.update()
        obj.matrix_world = world
    obj.mc_model.role = role
    obj.mc_model.owner = owner


def _cube_mesh(name, size):
    x, y, z = size * .5
    verts = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z),
             (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], FACES)
    mesh.update()
    return mesh


def _project_uv(obj, root):
    mesh = obj.data
    uv = mesh.uv_layers.get("MC Projection") or mesh.uv_layers.new(name="MC Projection")
    mesh.uv_layers.active = uv
    uv.active_render = True
    matrix = root.matrix_world.inverted() @ obj.matrix_world
    normal_matrix = matrix.to_3x3().inverted_safe().transposed()
    for poly in mesh.polygons:
        normal = normal_matrix @ poly.normal
        axis = max(range(3), key=lambda i: abs(normal[i]))
        side = ((3, 1), (0, 2), (5, 4))[axis][normal[axis] > 0]
        for loop in poly.loop_indices:
            x, y, z = to_game(matrix @ mesh.vertices[mesh.loops[loop].vertex_index].co)
            # Blender stores image rows bottom-up. The game projects UVs in top-down order.
            u, v = ((x, 1-y), (-z, 1-y), (-x, 1-y), (z, 1-y), (x, z), (x, -z))[side]
            uv.data[loop].uv = (u, 1-v)


def update_guide(root):
    guide = root.mc_model.guide
    if guide:
        x, y, z = root.mc_model.cells
        guide.scale = (x, z, y)
        guide.location = (x - 1, 1 - z, y - 1)
        guide.hide_viewport = not root.mc_model.show_cells


def create_root(context, key, cells=(1, 1, 1), *, location=None, kind='MESH'):
    scene = context.scene
    if not key.strip() or any(o.mc_model.key == key for o in roots(scene)):
        raise ValueError("请填写唯一模型 ID。相同模型请添加实例")
    source = bpy.data.collections.new('MC ' + key)
    scene.collection.children.link(source)
    root = _new(source, key)
    root.empty_display_size = .18
    root.location = scene.cursor.location if location is None else location
    root.mc_model.role = 'ROOT'
    root.mc_model.source = source
    root.mc_model.key = key
    root.mc_model.kind = kind
    root.mc_model.cells = cells
    source.instance_offset = root.location
    guide = _new(scene.collection, '占格 ' + key)
    guide.empty_display_type = 'CUBE'
    guide.empty_display_size = 1
    guide.hide_render = guide.hide_select = True
    guide.show_in_front = True
    _bind(guide, root, 'CELLS')
    root.mc_model.guide = guide
    update_guide(root)
    context.view_layer.update()
    activate(context, root)
    return root


def apply_slot(scene, obj):
    """Only managed meshes with an explicit slot opt in to six-face material assignment."""
    root = root_of(obj)
    if not root or root.mc_model.kind != 'CUBE':
        return
    slot = root.mc_model.key
    block = scene.mc_pbr_blocks.get(slot)
    if (not block or not obj.mc_model.preview or obj.type != 'MESH'
            or obj.mode != 'OBJECT'):
        return
    mats = []
    for face in records.FACE_SLOTS:
        item = records.face_material(scene, block, face)
        mats.append(materials.ensure_set_material(item) if item else materials.missing_material())
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    root = root_of(obj)
    if root and root.matrix_world.determinant() != 0:
        _project_uv(obj, root)
        transform = (root.matrix_world.inverted() @ obj.matrix_world).to_3x3().inverted_safe().transposed()
        preview._assign_block_faces(obj.data, mats, transform)


def refresh_slots(scene, slot=None):
    for obj in scene.objects:
        if obj.mc_model.role == 'PART' and (slot is None or (root_of(obj) and root_of(obj).mc_model.key == slot)):
            apply_slot(scene, obj)


def _cuboid(scene, root, owner, role, name, low, high, bone=""):
    center = (low + high) * .5
    size = Vector(abs(a - b) for a, b in zip(high, low))
    if min(size) < 1e-6:
        raise ValueError('方盒各轴必须有正厚度')
    target = root.mc_model.source if role == 'PART' else scene.collection
    obj = _new(target, name, _cube_mesh(name, size))
    _bind(obj, owner, role, bone=bone)
    bpy.context.view_layer.update()
    obj.matrix_world = root.matrix_world @ Matrix.Translation(center)
    bpy.context.view_layer.update()
    if role in BOX_ROLES:
        obj.display_type = 'WIRE'
        obj.show_in_front = obj.hide_render = True
        obj.color = COLORS[role]
    else:
        _project_uv(obj, root)
    return obj


def _corners(bounds):
    return [to_blender([v / 16 for v in xyz]) for xyz in (bounds[:3], bounds[3:])]


def add_cuboid(scene, root, name, bounds, material=None):
    """A modeling shortcut. Partial boxes are ordinary editable meshes with loop UVs."""
    obj = _cuboid(scene, root, root, 'PART', name, *_corners(bounds))
    obj.mc_model.part_id = name
    if root.mc_model.kind == 'CUBE':
        obj.mc_model.preview = True
        apply_slot(scene, obj)
    elif material:
        obj.data.materials.append(material)
    return obj


def _lamp_id(root):
    used = {o.mc_model.light_id for o in members(root) if o.mc_model.role == 'LIGHT'}
    return next(name for i in range(len(used) + 1) if (name := 'light' if not i else f'light{i}') not in used)


def add_light(root, owner, position, *, bone='', light=None):
    data = bpy.data.lights.new('MC Point', 'POINT')
    data.color = light.rgb if light else (1., .8, .5)
    data.energy = (light.intensity if light else 1.) * WATTS
    data.shadow_soft_size = (light.radius if light else .1) * UNIT
    data.use_custom_distance = True
    data.cutoff_distance = (light.distance if light else 14.) * UNIT
    data.use_shadow = light.shadows if light else True
    obj = _new(root.mc_model.source, 'MC Point', data)
    obj.mc_model.light_id = light.name if light else _lamp_id(root)
    _bind(obj, owner, 'LIGHT', bone=bone)
    bpy.context.view_layer.update()
    obj.matrix_world = Matrix.Translation(position)
    return obj


def placement_matrix(root, direction=0):
    # Blender X/Z/-Y corresponds to game X/Y/Z. Rotate north to east clockwise from above.
    rotation = Matrix.Rotation(-direction * pi / 2, 4, 'Z')
    if root.mc_model.key == 'door' and root.mc_model.preview_open:
        panel = next((o for o in members(root)
                      if o.mc_model.role == 'PART' and o.mc_model.part_id == 'panel'), None)
        if not panel:
            raise ValueError('请将门板的节点 ID 设为 panel')
        pivot = (root.matrix_world.inverted() @ panel.matrix_world).translation
        return (rotation @ Matrix.Translation(pivot) @ Matrix.Rotation(-pi / 2, 4, 'Z')
                @ Matrix.Translation(-pivot))
    # Re-anchor the rotated footprint at its minimum game XYZ corner.
    sx, _, sz = root.mc_model.cells
    dx, dz = [(0, 0), (sz - 1, 0), (sx - 1, sz - 1), (0, sx - 1)][direction]
    (x, y, z), tilt = models.placement(root.mc_model.key)
    offset = Vector((x, -z, y)) * (UNIT / 16)
    return (Matrix.Translation(Vector((dx, -dz, 0)) * UNIT) @ rotation @ Matrix.Translation(offset)
            @ Matrix.Rotation(tilt, 4, 'X'))


def instantiate(context, root, *, instance=None, placement=None):
    context.view_layer.update()
    transform = placement_matrix(root, placement) if placement is not None else None
    root.mc_model.source.instance_offset = root.matrix_world.translation
    if instance is None:
        instance = _new(context.scene.collection, root.mc_model.key + ' 实例')
        instance.instance_type = 'COLLECTION'
        instance.location = context.scene.cursor.location
        instance.empty_display_size = .2
    if instance.mc_model.role not in ('NONE', 'INSTANCE') or instance.instance_type != 'COLLECTION':
        raise ValueError('请先选中一个模型实例')
    instance.instance_collection = root.mc_model.source
    instance.mc_model.role = 'INSTANCE'
    instance.mc_model.owner = root
    if placement is not None:
        loc = Matrix.Translation(context.scene.cursor.location)
        instance.matrix_world = loc @ transform @ root.matrix_world.to_3x3().inverted().to_4x4()
    activate(context, instance)
    return instance


def import_model(context, key, model, location=None):
    models.validate(key, model)
    mesh_uv.ensure_materials(context.scene, model)
    root = create_root(context, key, model.cells, location=location, kind=model.kind)
    root.mc_model.follow_collision = model.selection is None
    scene = context.scene
    owners = {'': root}
    origins = {'': models.CENTER}
    if not model.nodes:
        owners['body'] = add_cuboid(scene, root, 'body', models.FULL)
        origins['body'] = models.CENTER
    for index, node in enumerate(model.nodes):
        mesh = bpy.data.meshes.new(node.name)
        pivot = mesh_uv.build(mesh, node, to_blender,
                              lambda name: materials.ensure_set_material(records.set_by_name(scene, name)))
        obj = _new(root.mc_model.source, node.name, mesh)
        _bind(obj, root, 'PART')
        obj.location = pivot
        obj.mc_model.part_id = node.name
        obj.mc_model.order = index
        owners[node.name] = obj
        origins[node.name] = node.pivot
    for role, boxes in [('COLLISION', model.collision), ('SELECTION', model.selection or ())]:
        for index, box in enumerate(boxes):
            obj = _cuboid(scene, root, owners[box.owner], role, role, *_corners(box.bounds))
            obj.mc_model.order = index
    for index, light in enumerate(model.lights):
        pos = tuple(a + b for a, b in zip(origins[light.owner], light.offset))
        obj = add_light(root, owners[light.owner], root.matrix_world @ to_blender(pos), light=light)
        # Imported nodes have identity local axes. Keep offsets out of world-space f32 arithmetic.
        x, y, z = light.offset
        obj.location = Vector((x, -z, y)) * UNIT
        obj.mc_model.order = index
    context.view_layer.update()
    return root


def load_model(scene, key):
    from ..storage import pack
    from .gltf_import import read

    models.validate_key(key)
    path = records.game_db_abs(scene)
    mode = pack.model_roster(path).get(key)
    if not mode:
        raise ValueError(f'{key} 未登记或采用专用渲染，请刷新名单')
    source = pack.read_model(path, key)
    if source is None:
        if key not in models.NAMED_SLOTS:
            return models.Model(collision=(models.Box(models.FULL),))
        folder = scene.mc_model_source.strip()
        source = Path(records.resolve_path(folder, ())) / (key + '.glb')
        if not folder or not source.is_file():
            raise ValueError(f'游戏包没有 {key}.glb，请将内置 GLB 目录指向 crates/mc-content/models')
    model = read(key, source)
    models.validate_game_model(key, model, mode)
    return model


def from_template(context, key, template):
    if template in ('EMPTY', 'ENTITY'):
        return create_root(context, key, kind='ENTITY' if template == 'ENTITY' else 'MESH')
    if template == 'TORCH':
        from .templates import torch
        return torch(context, key)
    if template == 'IMPORT':
        return import_model(context, key, load_model(context.scene, key))
    if template == 'CUBE':
        return import_model(context, key, models.Model(collision=(models.Box(models.FULL),)))
    item = mesh_uv.template_material(context.scene, 'stone_slab')
    root = create_root(context, key)
    body = add_cuboid(context.scene, root, 'body', (0, 0, 0, 16, 8, 16), item.material)
    add_box(context, root, body, 'COLLISION')
    return root


def _positioned(obj, root, depsgraph):
    evaluated = obj.evaluated_get(depsgraph)
    matrix = root.matrix_world.inverted() @ evaluated.matrix_world
    return [matrix @ v.co for v in evaluated.data.vertices]


def add_box(context, root, owner, role, bone=''):
    if role not in BOX_ROLES:
        raise ValueError('未知的框类型')
    if owner.type == 'MESH':
        points = _positioned(owner, root, context.evaluated_depsgraph_get())
        if not points:
            raise ValueError('网格没有顶点')
        low, high = [Vector(fn(axis) for axis in zip(*points)) for fn in (min, max)]
    else:
        center = root.matrix_world.inverted() @ context.scene.cursor.location if bone else Vector((0., 0., 0.))
        low, high = center - Vector((1, 1, 1)), center + Vector((1, 1, 1))
    obj = _cuboid(context.scene, root, owner, role, role, low, high, bone)
    if role == 'SELECTION':
        root.mc_model.follow_collision = False
    return obj


def attach(scene, root, obj, owner, role, bone=''):
    if len(obj.users_scene) > 1:
        raise ValueError('请先将跨场景共享的对象复制为独立对象')
    if obj == owner or obj == root or root_of(owner) != root:
        raise ValueError('请选择同一模型下的根、部件或骨架作为绑定目标')
    if owner.mc_model.role not in ('ROOT', 'PART', 'RIG') or owner in obj.children_recursive:
        raise ValueError('绑定目标无效或构成循环')
    if bone and (owner.type != 'ARMATURE' or bone not in owner.data.bones):
        raise ValueError('目标骨骼不存在')
    if obj.mc_model.role not in ('NONE', role) or root_of(obj) not in (None, root):
        raise ValueError('对象已有其他用途或所属模型，请先解除绑定')
    if role == 'LIGHT' and (obj.type != 'LIGHT' or obj.data.type != 'POINT'):
        raise ValueError('只能显式绑定 Blender 点光源')
    if role in BOX_ROLES | {'PART'} and obj.type != 'MESH':
        raise ValueError('请选择 Blender 网格')
    if role == 'RIG' and obj.type != 'ARMATURE':
        raise ValueError('请选择骨架')
    if role in ('PART', 'RIG', 'LIGHT'):
        collection = root.mc_model.source
        if obj.name not in collection.objects:
            collection.objects.link(obj)
    _bind(obj, owner, role, bone=bone, keep_world=True)
    if role == 'PART' and not obj.mc_model.part_id:
        used = {o.mc_model.part_id for o in members(root)}
        obj.mc_model.part_id = next(f'part{i}' for i in range(1, len(used) + 2) if f'part{i}' not in used)
        if root.mc_model.kind == 'CUBE':
            obj.mc_model.part_id = 'body'
    if role == 'LIGHT' and not obj.mc_model.light_id:
        obj.mc_model.light_id = _lamp_id(root)
    if role == 'LIGHT' and not obj.data.use_custom_distance:
        obj.data.use_custom_distance = True
        obj.data.cutoff_distance = 14 * UNIT
    if role in BOX_ROLES:
        obj.display_type = 'WIRE'
        obj.show_in_front = obj.hide_render = True
        obj.color = COLORS[role]
        if role == 'SELECTION':
            root.mc_model.follow_collision = False


def detach(scene, obj):
    root = root_of(obj)
    if not root and obj.mc_model.owner:
        root = root_of(obj.mc_model.owner)
    if not root or obj == root or obj.mc_model.role in ('INSTANCE', 'CELLS'):
        raise ValueError('请选择已绑定的部件、框或灯光')
    if any(o.mc_model.owner == obj for o in scene.objects):
        raise ValueError('请先解除或转移依附在此对象上的绑定')
    world = obj.matrix_world.copy()
    obj.parent = None
    obj.matrix_world = world
    collection = root.mc_model.source
    if obj.name in collection.objects:
        if len(obj.users_collection) == 1:
            scene.collection.objects.link(obj)
        collection.objects.unlink(obj)
    if obj.mc_model.role in BOX_ROLES:
        obj.display_type = 'SOLID'
        obj.show_in_front = obj.hide_render = obj.hide_viewport = False
        obj.hide_set(False)
    if obj.mc_model.role == 'LIGHT' and not obj.mc_model.enabled:
        obj.mc_model.enabled = True
    obj.mc_model.role = 'NONE'
    obj.mc_model.owner = None


def _bounds(obj, root, depsgraph):
    points = _positioned(obj, root, depsgraph)
    coords = [tuple(v * 16 for v in to_game(p)) for p in points]
    if not coords or any(abs(v - round(v)) > .0001 for p in coords for v in p):
        raise ValueError(f'{obj.name} 顶点未对齐 1/16 格（0.125 Blender 单位）')
    points = [tuple(map(round, p)) for p in coords]
    lo, hi = (tuple(map(fn, zip(*points))) for fn in (min, max))
    mesh = obj.evaluated_get(depsgraph).data
    expected = set(product(*zip(lo, hi)))
    sides = set()
    for face in mesh.polygons:
        verts = [points[i] for i in face.vertices]
        for i in range(3):
            if len(verts) == 4 and len({v[i] for v in verts}) == 1 and len(set(verts)) == 4:
                sides.add((i, verts[0][i]))
    if set(points) != expected or len(mesh.polygons) != 6 or len(sides) != 6:
        raise ValueError(f'{obj.name} 不是轴对齐长方体，不能把复杂网格静默替换为包围盒')
    return (*lo, *hi)


def snap_box(context, root, obj):
    if (not obj or root_of(obj) != root or obj.type != 'MESH'
            or not (obj.mc_model.role in BOX_ROLES
                    or (obj.mc_model.role == 'PART' and root.mc_model.kind == 'CUBE'))):
        raise ValueError('请选择当前模型的方盒或框')
    if obj.modifiers or obj.data.shape_keys:
        raise ValueError('请先应用修改器或形态键')
    context.view_layer.update()
    matrix = root.matrix_world.inverted() @ obj.matrix_world
    inverse = matrix.inverted()
    snapped = [Vector(round(x * 8.) / 8. for x in (matrix @ v.co)) for v in obj.data.vertices]
    if len(snapped) != 8 or any(len(set(axis)) != 2 for axis in zip(*snapped)):
        raise ValueError('吸附后不能组成轴对齐方盒，请检查旋转和厚度')
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    for v, co in zip(obj.data.vertices, snapped):
        v.co = inverse @ co
    obj.data.update()
    if obj.mc_model.role == 'PART':
        apply_slot(context.scene, obj)


def export_model(context, root):
    if context.mode != 'OBJECT':
        raise ValueError('请先退出编辑模式，再校验或发布')
    context.view_layer.update()
    graph = context.evaluated_depsgraph_get()
    if root.mc_model.kind == 'ENTITY':
        raise ValueError('生物实体及骨骼动画请保存在 .blend 中，方块库不接收实体')
    objects = members(root)
    for obj in (root, *objects):
        if obj.mc_model.role == 'CELLS' or (obj.mc_model.role == 'LIGHT' and not obj.mc_model.enabled):
            continue
        if obj.hide_viewport or obj.name not in context.view_layer.objects:
            raise ValueError(f'{obj.name} 在视图层中被禁用，请启用后再导出（可以用眼睛图标隐藏）')
    # A manually unparented lamp must not disappear from its published model unnoticed.
    owners = {root, *objects}
    for obj in context.scene.objects:
        meta = obj.mc_model
        if (meta.role in BOX_ROLES | {'PART', 'RIG', 'LIGHT'} and meta.owner in owners
                and obj.parent != meta.owner):
            raise ValueError(f'{obj.name} 的显式绑定与父级不符，请重新绑定')
    nodes = []
    cube = root.mc_model.kind == 'CUBE'
    count = sum(obj.mc_model.role == 'PART' for obj in objects)
    if not count or (cube and count != 1):
        raise ValueError('默认立方体只接受一个完整方块，网格模型至少需要一个网格')
    origins = {root: models.CENTER}
    for obj in objects:
        meta = obj.mc_model
        if meta.role == 'CELLS':
            continue
        if not meta.owner or obj.parent != meta.owner or root_of(meta.owner) != root:
            raise ValueError(f'{obj.name} 的显式绑定与父级不符，请重新绑定')
        if meta.role == 'PART':
            if cube:
                if _bounds(obj, root, graph) != models.FULL:
                    raise ValueError('默认立方体须为完整的一格，复杂造型请改用网格 + UV')
                origins[obj] = models.CENTER
            else:
                node = mesh_uv.extract(context.scene, root, obj, graph, to_game)
                nodes.append(node)
                origins[obj] = node.pivot
        elif meta.role in ('RIG', 'HIT', 'HURT', 'TRIGGER') or obj.parent_type == 'BONE':
            raise ValueError(f'{obj.name} 是实体编辑对象，请保存在 .blend 中。当前游戏模型库尚不支持骨骼和实体事件')
    boxes = {'COLLISION': [], 'SELECTION': []}
    lights = []
    for obj in objects:
        meta = obj.mc_model
        if meta.role not in BOX_ROLES | {'LIGHT'}:
            continue
        target = meta.owner
        if target not in origins:
            raise ValueError(f'{obj.name} 必须绑定根或部件')
        owner = '' if target == root else ('body' if cube else target.mc_model.part_id)
        if meta.role in boxes:
            if meta.role != 'SELECTION' or not root.mc_model.follow_collision:
                boxes[meta.role].append(models.Box(_bounds(obj, root, graph), owner))
        elif meta.enabled:
            lamp = obj.evaluated_get(graph)
            data = lamp.data
            if lamp.type != 'LIGHT' or data.type != 'POINT' or not data.use_custom_distance:
                raise ValueError(f'{obj.name} 必须是启用自定义距离的点光源')
            # A cube's runtime origin is always the cell centre, even if the
            # artist moved the Blender object origin independently of its mesh.
            if lamp.constraints or (cube and target != root):
                pos = to_game(root.matrix_world.inverted() @ lamp.matrix_world.translation)
                offset = tuple(a - b for a, b in zip(pos, origins[target]))
            else:
                local = (lamp.matrix_parent_inverse @ lamp.matrix_basis).translation
                parent = target.evaluated_get(graph)
                axes = root.matrix_world.to_3x3().inverted() @ parent.matrix_world.to_3x3()
                x, y, z = axes @ local
                offset = tuple(v / UNIT if v else 0. for v in (x, z, -y))
            lights.append(models.Light(meta.light_id, owner, offset, tuple(data.color), data.energy / WATTS,
                                       data.shadow_soft_size / UNIT, data.cutoff_distance / UNIT, data.use_shadow))
    selection = None if root.mc_model.follow_collision else tuple(boxes['SELECTION'])
    model = models.Model(tuple(nodes), tuple(boxes['COLLISION']), selection, tuple(lights),
                         tuple(root.mc_model.cells))
    models.validate(root.mc_model.key, model)
    return model
