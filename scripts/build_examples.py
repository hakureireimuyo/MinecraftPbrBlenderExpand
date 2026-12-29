"""Build a portable native Blender study scene or a full editable copy of the game library."""
import argparse
import os
import shutil
import subprocess
import sys
from itertools import product
from math import cos, pi, sin
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mc_pbr_manager.domain import blocks, models, publication, texture_sets
from mc_pbr_manager.storage.images import write_pixels
from mc_pbr_manager.studio import assets, gltf


def paint(scene, name, rgb, **values):
    item = texture_sets.create_set(scene, name, 16)
    pixels = np.ones((16, 16, 4), dtype=np.float32)
    y, x = np.indices((16, 16))
    grain = ((x * 7 + y * 11 + x * y * 3) % 17 - 8) / 255
    if name == 'brick':
        grain[(y % 4 == 0) | ((x + 4 * (y // 4)) % 8 == 0)] -= .13
    pixels[:, :, :3] = np.clip(np.array(rgb) / 255 + grain[:, :, None], 0., 1.)
    write_pixels(item.albedo, pixels)
    for channel, amount in values.items():
        setattr(item, 'use_' + channel, True)
        pixels[:, :, :3] = amount
        write_pixels(getattr(item, channel), pixels)
    return item.material


def mesh_part(root, name, surfaces, materials):
    # Weld positions but keep loop UVs and material seams independent.
    indices, faces = {}, []
    for _, points, _ in surfaces:
        faces.append([indices.setdefault(p, len(indices)) for p in points])
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(list(indices), [], faces)
    mesh.update()
    uv = mesh.uv_layers.new(name='Paint')
    slots = {}
    for face, (material, _, coords) in zip(mesh.polygons, surfaces):
        if material not in slots:
            slots[material] = len(slots)
            mesh.materials.append(materials[material])
        face.material_index = slots[material]
        for index, coord in zip(face.loop_indices, coords):
            uv.data[index].uv = coord
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = root.location
    bpy.context.view_layer.update()
    assets.attach(bpy.context.scene, root, obj, root, 'PART')
    obj.mc_model.part_id = name
    return obj


def exposed_faces(cuts, solid):
    for index in sorted(solid):
        for axis, sign in product(range(3), (-1, 1)):
            neighbour = list(index)
            neighbour[axis] += sign
            if tuple(neighbour) in solid:
                continue
            a, b = (axis + 1) % 3, (axis + 2) % 3
            face = []
            for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                corner = list(index)
                corner[axis] += int(sign > 0)
                corner[a] += u
                corner[b] += v
                face.append(tuple(cuts[i][k] for i, k in enumerate(corner)))
            if sign < 0:
                face.reverse()
            x, y, z = (axis_cuts[i] for axis_cuts, i in zip(cuts, index))
            yield (x, y, z), axis, sign, face[0][axis], (
                [((8 - p[0]) / 8, (8 - p[1]) / 8, p[2] / 8 - 1) for p in face],
                [(p[a] / 16, p[b] / 16) for p in face])


def furnace_surfaces():
    cuts = ((0, 3, 4, 5, 11, 12, 13, 16), (0, 1, 3, 12, 16), (0, 2, 3, 8, 9, 10, 12, 14, 16))
    solid = set()
    for index in product(*(range(len(axis) - 1) for axis in cuts)):
        x, y, z = (axis[i] for axis, i in zip(cuts, index))
        arch = (3 <= x < 13 and 3 <= z < 8 or 4 <= x < 12 and z == 8 or 5 <= x < 11 and z == 9)
        vent = 4 <= x < 12 and z == 12
        if not ((arch and y < 12) or (vent and y < 3)):
            solid.add(index)
    for (_, y, z), axis, sign, plane, surface in exposed_faces(cuts, solid):
        interior = plane not in (0, 16)
        material = 'soot' if interior else 'brick'
        if interior and axis == 2 and sign > 0 and z == 2 and y >= 3:
            material = 'embers'
        if axis == 1 and y == 0 and z in (2, 10, 14):
            material = 'iron'
        yield material, *surface


def door_surfaces():
    # A welded panel with four window openings and a raised latch on each side.
    cuts = ((0, 2, 4, 7, 9, 12, 16), (0, 1, 2, 3), (0, 3, 5, 14, 16, 19, 23, 25, 29, 32))
    solid = set()
    for index in product(*(range(len(axis) - 1) for axis in cuts)):
        x, y, z = (axis[i] for axis, i in zip(cuts, index))
        window = x in (4, 9) and z in (19, 25)
        if (y == 1 and not window) or (x == 2 and z == 14) or z == 3:
            solid.add(index)
    for (x, _, z), _, _, _, surface in exposed_faces(cuts, solid):
        yield ('iron' if z == 3 or (x == 2 and z == 14) else 'timber'), *surface


def build_furniture(context, materials):
    scene = context.scene
    door = assets.create_root(context, 'door', cells=(1, 2, 1), location=(-4, 2.5, 0))
    panel = mesh_part(door, 'panel', list(door_surfaces()), materials)
    # Keep the mesh in place while moving the Blender origin to the centre of the hinge.
    hinge = assets.to_blender((3 / 32, 1., 3 / 32))
    for vertex in panel.data.vertices:
        vertex.co -= hinge
    panel.location = hinge
    context.view_layer.update()
    assets.add_box(context, door, panel, 'COLLISION')
    bench = assets.create_root(context, 'bench', cells=(2, 1, 1), location=(-1, -3, 0))
    for name, bounds in [('seat', (0, 6, 2, 32, 8, 14)), ('back', (0, 8, 12, 32, 16, 14)),
                         ('left', (2, 0, 3, 5, 6, 13)), ('right', (27, 0, 3, 30, 6, 13))]:
        part = assets.add_cuboid(scene, bench, name, bounds, materials['timber'])
        assets.add_box(context, bench, part, 'COLLISION')
    return door, bench


def saw_surfaces():
    # Two UV islands for the sides of the toothed blade, a separate strip around its rim.
    outline = [(r * cos(t), r * sin(t)) for i in range(25)
               for t, r in [(pi * i / 24, .86 if i % 2 == 0 else .68)]]
    for side in (-1, 1):
        points = outline if side == -1 else outline[::-1]
        yield ('iron', [(x, side / 16, z) for x, z in points],
               [(.5 + x * .5, .5 + z * .5) for x, z in points])
    for (x, z), (u, v) in zip(outline, outline[1:]):
        yield ('edge', [(x, -1/16, z), (x, 1/16, z), (u, 1/16, v), (u, -1/16, v)],
               [(0, 0), (0, 1/16), (1/8, 1/16), (1/8, 0)])


def build_scene(context, catalog):
    scene = context.scene
    materials = {
        'brick': paint(scene, 'brick', (151, 124, 101), roughness=.84),
        'soot': paint(scene, 'soot', (61, 51, 48), roughness=.96),
        'embers': paint(scene, 'embers', (247, 104, 33), emissive=.8),
        'iron': paint(scene, 'iron', (104, 126, 144), metallic=.84, roughness=.41),
        'edge': paint(scene, 'edge', (208, 215, 219), metallic=.95, roughness=.28),
        'timber': paint(scene, 'timber', (146, 94, 56), roughness=.74),
    }
    for key, name in [('stone', 'brick'), ('jungle_log', 'timber'), ('glowstone', 'embers')]:
        scene.mc_pbr_blocks[key].all_set = name
    ok, message = blocks.publish_game_db(scene)
    if not ok:
        raise ValueError(message)
    scene.cursor.location = (-1.25, 0, 0)
    furnace = assets.create_root(context, 'furnace')
    shell = mesh_part(furnace, 'shell', list(furnace_surfaces()), materials)
    assets.add_box(context, furnace, furnace, 'COLLISION')
    lamp = assets.add_light(furnace, shell, furnace.location + assets.to_blender((.5, .33, .23)))
    lamp.data.color, lamp.data.energy, lamp.data.cutoff_distance = (1., .23, .04), 48., 9.
    lamp.mc_model.light_id = 'fire'
    base = (0, 0, 0, 16, 8, 16)
    blade_box = (1, 8, 7, 15, 15, 9)
    cutter = assets.create_root(context, 'stonecutter', location=(1.25, 0, 0))
    body = assets.add_cuboid(scene, cutter, 'base', base, materials['brick'])
    assets.add_box(context, cutter, body, 'COLLISION')
    blade = mesh_part(cutter, 'blade', list(saw_surfaces()), materials)
    # The blade can rotate around its Blender origin without raising the walking surface.
    for bounds, owner in [(base, body), (blade_box, blade)]:
        assets._cuboid(scene, cutter, owner, 'SELECTION', 'Pick', *assets._corners(bounds))
    cutter.mc_model.follow_collision = False
    build_furniture(context, materials)
    fence = assets.create_root(context, 'fence', location=(4, 2.5, 0))
    for name, bounds in [('post', (6, 0, 6, 10, 16, 10)), ('lower', (0, 4, 7, 16, 6, 9)),
                         ('upper', (0, 11, 7, 16, 13, 9))]:
        rail = assets.add_cuboid(scene, fence, name, bounds, materials['timber'])
        assets.add_box(context, fence, rail, 'COLLISION')
    for x, key in [(-2, 'stone'), (0, 'torch'), (2, 'stone_slab')]:
        assets.import_model(context, key, catalog[key], location=(x, 2.5, 0))
    scene.cursor.location = (0, 0, 0)
    for root in assets.roots(scene):
        root.mc_model.show_boxes = root.mc_model.show_cells = False
    assets.activate(context, shell)
    return furnace, cutter


def prepare(game, source, folder):
    import addon_utils

    folder.mkdir(parents=True, exist_ok=False)
    os.chdir(folder)
    path = folder / 'assets/models'
    path.parent.mkdir(parents=True)
    path.mkdir()
    for key in models.NAMED_SLOTS:
        shutil.copyfile(source / f'{key}.glb', path / f'{key}.glb')
    subprocess.run([game, 'roster', '--output', folder / 'assets/pbr/materials.sqlite'], check=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if not addon_utils.enable('mc_pbr_manager', default_set=True):
        raise RuntimeError('Cannot enable mc_pbr_manager')
    bpy.context.preferences.addons['mc_pbr_manager'].preferences.minecraft = str(game)
    scene = bpy.context.scene
    scene.mc_pbr_library_db = '//library.sqlite'
    scene.mc_pbr_game_db = '//assets/pbr/materials.sqlite'
    scene.mc_model_source = '//assets/models/'
    return {entry.name: assets.load_model(scene, entry.name) for entry in scene.mc_model_states}


def close():
    import addon_utils

    addon_utils.disable('mc_pbr_manager', default_set=True)


def model_signature(model):
    """Ignore primitive order, not winding, UV seams, pivots or light ownership."""
    def rounded(values):
        return tuple(round(value, 5) for value in values)

    def face(triangle):
        a, b, c = map(rounded, triangle.corners)
        return triangle.material, min((a, b, c), (b, c, a), (c, a, b))

    return {
        'cells': model.cells,
        'mesh': {n.name: (rounded(n.pivot), sorted(map(face, n.triangles))) for n in model.nodes},
        'collision': sorted(b.bounds for b in model.collision),
        'selection': sorted(b.bounds for b in model.selection or ()),
        'lights': {light.name: (light.owner if model.nodes else '', light.shadows,
                                rounded((*light.offset, *light.rgb, light.intensity, light.distance, light.radius)))
                   for light in model.lights},
    }


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True, help='Path to the minecraft executable')
    parser.add_argument('--models', type=Path, required=True, help='Game crates/mc-content/models directory')
    parser.add_argument('--output', type=Path, required=True, help='New directory, separate from the game')
    parser.add_argument('--all-models', action='store_true', help='Import the entire game catalog instead of examples')
    args = parser.parse_args(argv)
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Run in a fresh background Blender process with --factory-startup')
    folder = args.output.resolve()
    catalog = prepare(args.game.resolve(), args.models.resolve(), folder)
    try:
        context = bpy.context
        if args.all_models:
            for i, (key, model) in enumerate(catalog.items()):
                root = assets.import_model(context, key, model, location=((i%8 - 3.5)*2.5, (i//8 - 2.5)*2.5, 0))
                root.mc_model.show_cells = root.mc_model.show_boxes = False
        else:
            build_scene(context, catalog)
        definitions = {r.mc_model.key: assets.export_model(context, r) for r in assets.roots(context.scene)}
        if not args.all_models:
            for key, model in definitions.items():
                gltf.export(context, key, model, draft=folder / 'drafts' / (key + '.glb'))
        published = {key: model for key, model in definitions.items() if key in catalog}
        print(publication.publish_models(context, published))
        for key, model in published.items():
            reloaded = assets.load_model(context.scene, key)
            expected, actual = model_signature(model), model_signature(reloaded)
            if changed := [field for field in expected if expected[field] != actual[field]]:
                raise ValueError(f'{key}: GLB round trip changed {changed}')
        bpy.ops.wm.save_as_mainfile(filepath=str(folder / ('blocks.blend' if args.all_models else 'examples.blend')))
        print('Saved', len(definitions), 'definitions to', folder)
    finally:
        close()


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:])
