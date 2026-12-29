"""Map Blender glTF I/O's decoded scene to editable static block definitions."""
from math import ceil
from pathlib import Path
from struct import error as StructError

from mathutils import Matrix, Quaternion, Vector

from ..domain import models


def read(key, source, *, draft=False):
    """Read a bounded GLB without asking Blender to load arbitrary external files."""
    from io_scene_gltf2.io.com.gltf2_io import gltf_from_dict
    from io_scene_gltf2.io.imp.gltf2_io_gltf import glTFImporter

    models.validate_key(key)
    if isinstance(source, Path):
        with source.open('rb') as stream:
            source = stream.read(models.MAX_BYTES + 1)
    if not 0 < len(source) <= models.MAX_BYTES:
        raise ValueError(f'{key}.glb 为空或超过 8 MiB')
    gltf = glTFImporter(key + '.glb', {'import_user_extensions': []})
    try:
        doc, gltf.glb_buffer = gltf.load_glb(memoryview(source))
        gltf.check_version(doc)
        gltf.data = gltf_from_dict(doc)
        gltf.checks()
        data = gltf.data
        if data.buffers and (len(data.buffers) != 1 or data.buffers[0].uri is not None
                             or gltf.glb_buffer is None or not 0 < data.buffers[0].byte_length <= len(gltf.glb_buffer)):
            raise ValueError('只接受缓冲内嵌的 GLB')
        if any(view.buffer != 0 or (view.byte_offset or 0) < 0 or view.byte_length <= 0
               or (view.byte_offset or 0) + view.byte_length > data.buffers[0].byte_length
               or (view.byte_stride is not None and not 4 <= view.byte_stride <= 252)
               for view in data.buffer_views or []):
            raise ValueError('网格缓冲区越界或步幅无效')
        if (data.animations or data.skins or set(data.extensions_used or []) - {'KHR_lights_punctual'}
                or any(not 1 <= a.count <= 2048 * 3 or (a.sparse and not 1 <= a.sparse.count <= a.count)
                       for a in data.accessors or [])):
            raise ValueError('仅支持游戏静态模型、点光源和每个模型最多 2048 个三角形')
        return _definition(gltf, key, draft)
    except (AssertionError, AttributeError, KeyError, IndexError, TypeError, RuntimeError,
            OverflowError, ValueError, StructError) as exc:
        raise ValueError(f'{key}.glb 无法作为方块定义载入：{exc}') from exc
    finally:
        gltf.log.flush()


def _slot(data, key, index, draft):
    if index is None:
        raise ValueError('网格没有材质槽')
    mat = data.materials[index]
    pbr = mat.pbr_metallic_roughness
    name = mat.name
    slots = ((pbr and pbr.base_color_texture, 'basecolor'),
             (pbr and pbr.metallic_roughness_texture, 'orm'),
             (mat.normal_texture, 'normal'), (mat.occlusion_texture, 'orm'),
             (mat.emissive_texture, 'emissive'))
    if not any(info for info, _ in slots):
        if name and (draft or name in models.NAMED_SLOTS.get(key, ())):
            return name
    elif (name and name not in models.NAMED_SLOTS.get(key, ())
          and mat.alpha_mode == 'MASK' and mat.alpha_cutoff in (None, .5) and mat.emissive_factor == [1, 1, 1]
          and pbr and pbr.base_color_factor in (None, [1, 1, 1, 1])
          and pbr.metallic_factor in (None, 1) and pbr.roughness_factor in (None, 1)
          and mat.normal_texture and mat.normal_texture.scale in (None, 1)
          and mat.occlusion_texture and mat.occlusion_texture.strength in (None, 1)
          and all(info and not info.tex_coord and
                  data.images[data.textures[info.index].source].uri == f'../../textures/{name}/{slot}.png'
                  for info, slot in slots)):
        return name
    raise ValueError(f'材质 {name!r} 不是约定槽或插件发布的标准套装，不能无损恢复画布；请用 Blender 常规导入')


def _transform(node):
    if node.matrix is not None:
        return Matrix([node.matrix[i::4] for i in range(4)])
    x, y, z, w = node.rotation or (0, 0, 0, 1)
    return Matrix.LocRotScale(node.translation, Quaternion((w, x, y, z)), node.scale)


def _definition(gltf, key, draft):
    from io_scene_gltf2.io.imp.gltf2_io_binary import BinaryData

    data = gltf.data
    nodes, collision, selection, lamps = [], [], [], []
    origins = {'': models.CENTER}
    visited = set()
    count = 0

    def values(index):
        if not 0 <= index < len(data.accessors):
            raise ValueError('网格访问器索引越界')
        return BinaryData.get_data_from_accessor(gltf, index, cache=True)

    def visit(index, parent, owner):
        nonlocal count
        if not 0 <= index < len(data.nodes) or index in visited or len(visited) >= 256:
            raise ValueError('场景节点重复、循环或过多')
        visited.add(index)
        node = data.nodes[index]
        transform = parent @ _transform(node)
        name = node.name or ''
        if node.mesh is not None:
            helper = name.startswith(('collision', 'selection'))
            triangles, points = [], []
            for part in data.meshes[node.mesh].primitives:
                if part.mode not in (None, 4) or part.targets:
                    raise ValueError('需要无形态键的三角形网格')
                xyz = values(part.attributes['POSITION'])
                order = [i for i, in values(part.indices)] if part.indices is not None else list(range(len(xyz)))
                if len(order) % 3 or not order or min(order) < 0 or max(order) >= len(xyz):
                    raise ValueError('三角形索引越界或不完整')
                positions = [tuple(transform @ Vector(v)) for v in xyz]
                if helper:
                    if len(points) + len(order) > 2048 * 3:
                        raise ValueError(f'{name} 的交互框网格过大，请改用长方体')
                    points.extend(positions[i] for i in order)
                    continue
                count += len(order) // 3
                if count > 2048:
                    raise ValueError('单模型最多 2048 个三角形')
                uv = values(part.attributes['TEXCOORD_0'])
                material = _slot(data, key, part.material, draft)
                reverse = transform.determinant() < 0
                for start in range(0, len(order), 3):
                    face = order[start:start + 3]
                    if reverse:
                        face.reverse()
                    corners = tuple((*positions[i], *uv[i]) for i in face)
                    triangles.append(models.Triangle(material, corners))
            if helper:
                bounds = [fn(axis) * 16 for fn in (min, max) for axis in zip(*points)]
                if any(abs(v - round(v)) > .001 for v in bounds):
                    raise ValueError(f'{name} 未对齐 1/16 格')
                boxes = collision if name.startswith('collision') else selection
                boxes.append(models.Box(tuple(map(round, bounds)), owner))
            else:
                owner = name
                origins[name] = tuple(transform.translation)
                nodes.append(models.Node(name, origins[name], tuple(triangles)))
        if ref := (node.extensions or {}).get('KHR_lights_punctual'):
            light = data.extensions['KHR_lights_punctual']['lights'][ref['light']]
            if light['type'] != 'point' or 'range' not in light:
                raise ValueError(f'{name} 需要有范围的点光源')
            extra = {**(node.extras or {}), **(light.get('extras') or {})}
            offset = tuple(v - p for v, p in zip(transform.translation, origins[owner]))
            lamps.append(models.Light(name, owner, offset, tuple(light.get('color', (1., 1., 1.))),
                                      light.get('intensity', 1.), extra.get('source_radius', .1),
                                      light['range'], extra.get('casts_shadows', True)))
        for child in node.children or []:
            visit(child, transform, owner)

    for root in data.scenes[data.scene or 0].nodes or []:
        visit(root, Matrix.Identity(4), '')
    cells = models.cells_for(key)
    if draft and nodes:
        # GLB has no gameplay footprint. Size the editing guide to fit the draft;
        # any unoccupied cells remain authoring data in the .blend.
        extent = [cells]
        extent.extend(v[:3] for n in nodes for tri in n.triangles for v in tri.corners)
        extent.extend(tuple(v / 16 for v in b.bounds[3:]) for b in collision + selection)
        extent.extend(tuple(p + v for p, v in zip(origins[lamp.owner], lamp.offset)) for lamp in lamps)
        cells = tuple(ceil(max(axis)) for axis in zip(*extent))
    model = models.Model(tuple(nodes), tuple(collision), tuple(selection) or None, tuple(lamps), cells)
    models.validate(key, model)
    return model
