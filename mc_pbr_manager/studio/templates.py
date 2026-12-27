"""Editable Blender templates. No template-specific geometry is required by the renderer."""
from math import asin, atan2, cos, hypot, sin

import bpy

from ..domain import models
from . import assets, mesh_uv


def torch(context, key):
    scene = context.scene
    material = mesh_uv.template_material(scene, 'torch')
    root = assets.create_root(context, key)
    # Four connected rings, including the shoulder. No overlapping caps or internal faces.
    points = [(x * r / 8, y * r / 8, h / 8 - 1)
              for h, r in ((0, 1), (11, 1), (11, 2), (14, 2))
              for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    faces, islands = [], []
    for ring, (low, high) in enumerate(((1, 12), (0, 1), (13, 16))):
        for side in range(4):
            i, j = ring * 4 + side, ring * 4 + (side + 1) % 4
            faces.append((i, j, j + 4, i + 4))
            u = side * 4
            islands.append(((u, low), (u + 4, low), (u + 4, high), (u, high)))
    faces.extend(((3, 2, 1, 0), (12, 13, 14, 15)))
    islands.extend((((0, 1), (2, 1), (2, 0), (0, 0)), ((0, 12), (4, 12), (4, 13), (0, 13))))
    mesh = bpy.data.meshes.new(key)
    mesh.from_pydata(points, [], faces)
    mesh.update()
    uv = mesh.uv_layers.new(name='Paint')
    for face, coords in zip(mesh.polygons, islands):
        for index, (u, v) in zip(face.loop_indices, coords):
            uv.data[index].uv = (u / 16, v / 16)
    mesh.materials.append(material.material)
    obj = assets._new(root.mc_model.source, 'body', mesh)
    assets._bind(obj, root, 'PART')
    obj.mc_model.part_id = 'body'
    root.mc_model.follow_collision = False
    for i, bounds in enumerate(((7, 0, 7, 9, 11, 9), (6, 11, 6, 10, 14, 10))):
        box = assets._cuboid(scene, root, obj, 'SELECTION', 'Pick', *assets._corners(bounds))
        box.mc_model.order = i
    flame = models.Light('flame', 'body', (0., 4.5 / 16, 0.), (1., .52, .18), .93, .1, 14., True)
    assets.add_light(root, obj, root.matrix_world @ assets.to_blender((.5, 12.5 / 16, .5)), light=flame)
    # With the head 5/16 from the wall, the closest lower edge must touch its plane.
    angle = asin(5 / hypot(12.5, 1)) - atan2(1, 12.5)
    root.mc_model.tilt = angle
    root.mc_model.shift = (0., 4.5 * (1 - cos(angle)), -3 - 4.5 * sin(angle))
    context.view_layer.update()
    return root
