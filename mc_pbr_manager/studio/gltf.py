"""Export evaluated, explicitly bound geometry through Blender's glTF 2.0 exporter."""
import os
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector

from ..domain import models
from . import assets, mesh_uv

_EXPORT_ID = 'mc_pbr_manager'
_active = ContextVar('mc_gltf_export', default=None)


def _xyz(co):
    # One temporary Blender unit is one metre. The exporter performs the Y-up conversion.
    x, y, z = co
    return Vector((x, -z, y))


def _standard_material(doc, name):
    """A new slot has no implicit game lookup. Use actual glTF relative image references."""
    from io_scene_gltf2.io.com import gltf2_io as io

    def texture(slot):
        doc.images.append(io.Image.from_dict({'uri': f'../../textures/{name}/{slot}.png'}))
        doc.textures.append(io.Texture.from_dict({'source': len(doc.images) - 1}))
        return {'index': len(doc.textures) - 1}

    orm = texture('orm')
    return io.Material.from_dict({
        'name': name, 'alphaMode': 'MASK', 'alphaCutoff': .5,
        'pbrMetallicRoughness': {'baseColorTexture': texture('basecolor'),
                                 'metallicRoughnessTexture': orm},
        'occlusionTexture': orm, 'normalTexture': texture('normal'),
        'emissiveTexture': texture('emissive'), 'emissiveFactor': [1., 1., 1.],
    })


class ExportExtension:
    def gather_node_hook(self, node, obj, settings):
        job = _active.get()
        if job is None or settings.get('gltf_export_id') != _EXPORT_ID or obj.name not in job.lamps:
            return
        from io_scene_gltf2.io.com.gltf2_io_extensions import ChildOfRootExtension, Extension
        from io_scene_gltf2.io.com.lights_punctual import Light

        # The game uses relative intensities, not Blender watts. Use the official
        # light type on a transform node; no extra Blender light datablock or conversion.
        lamp = job.lamps[obj.name]
        light = Light(color=list(lamp.rgb), intensity=lamp.intensity, type='point', spot=None,
                      range=lamp.distance, name=lamp.name, extensions=None,
                      extras={'source_radius': lamp.radius, 'casts_shadows': lamp.shadows})
        ext = 'KHR_lights_punctual'
        ref = ChildOfRootExtension(name=ext, path=['lights'], extension=light.to_dict())
        node.extensions[ext] = Extension(name=ext, extension={'light': ref})
        job.lights_written += 1

    def gather_gltf_extensions_hook(self, doc, settings):
        job = _active.get()
        if job is None or settings.get('gltf_export_id') != _EXPORT_ID:
            return
        # Blender IDs are unique across *all* scenes. Restore the stable names in the
        # exporter, never by renaming the artist's objects or writing private extras.
        for node in doc.nodes:
            node.name = job.objects[node.name]
        for i, material in enumerate(doc.materials):
            name = job.materials[material.name]
            if name in job.explicit:
                doc.materials[i] = _standard_material(doc, name)
            else:
                material.name = name
        # The exporter reports hook exceptions as log messages instead of raising.
        job.completed = job.lights_written == len(job.lamps)


class _Export:
    def __init__(self, explicit):
        self.explicit = explicit
        self.objects = {}
        self.materials = {}
        self.lamps = {}
        self.lights_written = 0
        self.created = []
        self.completed = False

    def keep(self, data):
        self.created.append(data)
        return data

    def populate(self, scene, model):
        def add(name, data, location, parent=None):
            obj = self.keep(bpy.data.objects.new(name, data))
            scene.collection.objects.link(obj)
            self.objects[obj.name] = name
            obj.parent = parent
            obj.location = location
            return obj

        slots = {}
        for name in sorted(models.material_names({'': model})):
            mat = self.keep(bpy.data.materials.new(name))
            self.materials[mat.name] = name
            slots[name] = mat
        owners = {}
        for node in model.nodes:
            mesh = self.keep(bpy.data.meshes.new(node.name))
            pivot = mesh_uv.build(mesh, node, _xyz, slots.__getitem__)
            owners[node.name] = add(node.name, mesh, pivot)
        for role, boxes in [('collision', model.collision), ('selection', model.selection or ())]:
            for i, box in enumerate(boxes):
                low, high = (_xyz([v / 16 for v in side]) for side in (box.bounds[:3], box.bounds[3:]))
                size = Vector(abs(v) for v in high - low)
                mesh = self.keep(assets._cube_mesh(role, size))
                add(f'{role}_{i:02d}', mesh, (low + high) * .5)
        for lamp in model.lights:
            owner = owners.get(lamp.owner)
            position = _xyz(lamp.offset)
            if owner is None:
                position += _xyz(models.CENTER)
            obj = add(lamp.name, None, position, owner)
            self.lamps[obj.name] = lamp

    def write(self, context, model, target):
        window = context.window
        previous, layer = window.scene, window.view_layer
        scene = self.keep(bpy.data.scenes.new('MC GLB'))
        token = _active.set(self)
        try:
            self.populate(scene, model)
            window.scene = scene
            context.view_layer.update()
            result = bpy.ops.export_scene.gltf(
                filepath=str(target), gltf_export_id=_EXPORT_ID, export_format='GLB',
                use_active_scene=True, export_current_frame=True, export_yup=True,
                export_animations=False, export_skins=False, export_morph=False,
                export_materials='VIEWPORT', export_texcoords=True, export_extras=False,
                export_tangents=bool(self.explicit), export_lights=False,
            )
            if result != {'FINISHED'} or not self.completed:
                raise ValueError('GLB 导出失败，请启用 MC PBR 插件及 Blender 内置 glTF 2.0 导出器')
            if not 0 < target.stat().st_size <= models.MAX_BYTES:
                raise ValueError('导出的 GLB 为空或超过 8 MiB')
        finally:
            _active.reset(token)
            window.scene, window.view_layer = previous, layer
            bpy.data.batch_remove(ids=self.created)


def export(context, key, model, *, draft=None):
    models.validate(key, model)
    explicit = models.material_names({key: model}) - models.NAMED_SLOTS.get(key, set())
    if draft is not None:
        draft.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=draft.parent if draft is not None else None) as folder:
        path = Path(folder) / (key + '.glb')
        _Export(explicit if draft is None else set()).write(context, model, path)
        if draft is not None:
            os.replace(path, draft)
        else:
            return path.read_bytes()
