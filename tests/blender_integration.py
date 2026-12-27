"""Run in a fresh Blender background process. All writes are inside a new temporary project."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

import bpy
import bmesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_examples import addon, assets, build_scene, models, prepare, texture_sets
from mc_pbr_manager.domain import records
from mc_pbr_manager.storage import db
from mc_pbr_manager.studio import mesh_uv, preview
from mc_pbr_manager.ui.models import _action

check = TestCase()


def part(root, role, name=None):
    return next(o for o in assets.members(root) if o.mc_model.role == role
                and (name is None or o.mc_model.part_id == name))


def check_placements(context, roots):
    for key in ('door', 'bench'):
        root = roots[key]
        original = assets.export_model(context, root)
        models.validate_game_model(key, original, 'block')
        for opened in ([False, True] if key == 'door' else [False]):
            root.mc_model.preview_open = opened
            for direction in range(4):
                instance = assets.instantiate(context, root, placement=direction)
                context.view_layer.update()
                corners = [assets.to_game(instance.matrix_world @ assets.to_blender(v[:3])
                                          - context.scene.cursor.location)
                           for node in original.nodes for tri in node.triangles for v in tri.corners]
                size = original.cells[::-1] if direction % 2 else original.cells
                for axis, n in zip(zip(*corners), size):
                    check.assertGreaterEqual(min(axis), -1e-5)
                    check.assertLessEqual(max(axis), n + 1e-5)
                if key == 'door':
                    thickness = zip(*corners)
                    widths = [max(a) - min(a) for a in thickness]
                    check.assertAlmostEqual(widths[0 if opened ^ bool(direction % 2) else 2], 3 / 16, places=5)
        check.assertEqual(assets.export_model(context, root), original)


def check_torch(context, root):
    scene = context.scene
    head = part(root, 'PART', 'body')
    check.assertEqual(len([o for o in assets.members(root) if o.mc_model.role == 'PART']), 1)
    check.assertEqual(len(head.material_slots), 1)
    check.assertEqual(len(head.data.vertices), 16)
    from mc_pbr_manager.storage.images import read_pixels
    mask = read_pixels(records.set_by_name(scene, 'torch').emissive)
    check.assertEqual(mask[:12, :, 0].max(), 0.)
    check.assertEqual(mask[12:, :, 0].min(), 1.)
    for direction in range(4):
        instance = assets.instantiate(context, root, placement=direction)
        check.assertEqual(instance.instance_collection, root.mc_model.source)
        context.view_layer.update()
        relative = instance.matrix_world.translation - scene.cursor.location
        vertices = [relative + instance.matrix_world.to_3x3() @ v.co for v in head.data.vertices]
        axis = direction % 2 == 1
        contact = [v[int(not axis)] * (1 if direction < 2 else -1) for v in vertices]
        check.assertAlmostEqual(max(contact), 1., places=5)
    lamp = part(root, 'LIGHT')
    check.assertEqual(lamp.mc_model.owner, head)
    check.assertEqual(lamp.parent, head)
    head.name = 'Renamed in the Outliner'
    root.location = (4., -3., 2.)
    root.rotation_euler[2] = .71
    root.scale = (1.5, .8, 2.)
    # A parented studio light is not a declared emitter.
    data = bpy.data.lights.new('Fill', 'POINT')
    fill = bpy.data.objects.new('Fill', data)
    scene.collection.objects.link(fill)
    fill.parent = head
    head.location.x += .125
    lamp.location.z += .0625
    lamp.data.energy = 137.
    model = assets.export_model(context, root)
    check.assertFalse(model.collision)
    check.assertTrue(model.selection)
    check.assertEqual(len(model.lights), 1)
    light = model.lights[0]
    check.assertEqual(light.owner, 'body')
    check.assertEqual(light.name, 'flame')
    check.assertAlmostEqual(light.intensity, 1.37, places=5)
    for a, b in zip(light.offset, (0., .3125, 0.)):
        check.assertAlmostEqual(a, b, places=5)
    lamp.mc_model.enabled = False
    check.assertFalse(assets.export_model(context, root).lights)
    lamp.mc_model.enabled = True
    lamp.parent = None
    with check.assertRaisesRegex(ValueError, '父级'):
        assets.export_model(context, root)
    lamp.parent = head
    assets.attach(scene, root, fill, head, 'LIGHT')
    check.assertEqual(len(assets.export_model(context, root).lights), 2)
    assets.detach(scene, fill)
    check.assertEqual(len(assets.export_model(context, root).lights), 1)


def check_paint(context, cutter):
    scene = context.scene
    blade = part(cutter, 'PART', 'blade')
    assets.activate(context, blade)
    scene.mc_pbr_active_index = scene.mc_pbr_sets.find('edge')
    preview.paint_channel(scene, 'roughness')
    item = records.active_set(scene)
    check.assertEqual(item.material.node_tree.nodes.active.image, item.roughness)
    before = [p.material_index for p in blade.data.polygons]
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        bpy.ops.mesh.select_all(action='DESELECT')
        bm = bmesh.from_edit_mesh(blade.data)
        bm.faces.ensure_lookup_table()
        bm.faces[0].select_set(True)
        check.assertEqual(bpy.ops.mc_pbr.assign_uv(), {'FINISHED'})
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    after = [p.material_index for p in blade.data.polygons]
    check.assertNotEqual(before[0], after[0])
    check.assertEqual(before[1:], after[1:])
    texture_sets.load_library(scene)
    blade.scale.x = -1.
    m = assets.export_model(context, cutter)
    check.assertTrue(m.nodes[1].triangles)
    check.assertEqual(models.material_names({'stonecutter': m}), {'brick', 'iron', 'edge'})
    cutter.mc_model.kind = 'CUBE'
    with check.assertRaises(ValueError):
        assets.export_model(context, cutter)
    cutter.mc_model.kind = 'MESH'
    old = blade.data.uv_layers.active
    blade.data.uv_layers.remove(old)
    blade.data.update()
    check.assertFalse(blade.data.uv_layers[:])
    with check.assertRaisesRegex(ValueError, 'UV'):
        assets.export_model(context, cutter)


def exercise(context, folder, catalog, game):
    scene = context.scene
    check.assertEqual(len(scene.mc_model_states), len(catalog))
    check.assertFalse(scene.objects[:])
    build_scene(context, catalog)
    roots = {r.mc_model.key: r for r in assets.roots(scene)}
    torch = 'torch'
    scene.cursor.location = (8., 7., 2.)
    inst = assets.instantiate(context, roots['stone'])
    assets.instantiate(context, roots['furnace'], instance=inst)
    check.assertEqual(inst.instance_collection, roots['furnace'].mc_model.source)
    check.assertEqual(tuple(inst.location), (8., 7., 2.))
    check.assertEqual(len(assets.roots(scene)), 8)
    check_placements(context, roots)
    before = {k: assets.export_model(context, r) for k, r in roots.items()}
    check.assertEqual(before['door'].cells, (1, 2, 1))
    check.assertEqual(before['door'].nodes[0].pivot, (3 / 32, 1., 3 / 32))
    check.assertEqual(before['bench'].cells, (2, 1, 1))
    check.assertEqual(len(before['bench'].collision), 4)
    check.assertEqual(before['stone_slab'].cells, (1, 1, 1))
    check.assertEqual(before['furnace'].collision[0].bounds, models.FULL)
    check.assertEqual(before['furnace'].kind, 'MESH')
    check.assertEqual(before['stone_slab'].kind, 'MESH')
    check.assertEqual(before['stone'].kind, 'CUBE')
    check.assertTrue(before['furnace'].nodes[0].triangles)
    check.assertEqual(len(before['stonecutter'].selection), 2)
    project = str(folder / 'study.blend')
    bpy.ops.wm.save_as_mainfile(filepath=project)
    bpy.ops.wm.open_mainfile(filepath=project)
    scene = context.scene
    roots = {r.mc_model.key: r for r in assets.roots(scene)}
    after = {k: assets.export_model(context, r) for k, r in roots.items()}
    check.assertEqual(models.encode(before), models.encode(after))
    check.assertEqual(Path(records.library_db_abs(scene)), folder / 'library.sqlite')
    # Only the experimental cutter borrows a block ID, inside the temporary project.
    part(roots['furnace'], 'LIGHT').data.energy = 57.
    for key, temporary_id in [('furnace', 'furnace'), ('stonecutter', 'obsidian'), ('torch', 'torch'),
                              ('stone_slab', 'stone_slab'), ('door', 'door'), ('bench', 'bench')]:
        root = roots[key]
        root.mc_model.key = temporary_id
        assets.activate(context, root)
        check.assertEqual(bpy.ops.mc_pbr.model(action='PUBLISH'), {'FINISHED'})
    path = assets.model_path(scene)
    subprocess.run([game, 'models', path], check=True)
    changed = models.read(path)
    check.assertEqual({k for k in changed if changed[k] != catalog[k]}, {'obsidian', 'furnace'})
    names = {r['name'] for r in db.load_library_materials(records.game_db_abs(scene))}
    check.assertLessEqual(models.material_names(changed), names)
    with check.assertRaises(ValueError):
        _action(context, 'PUBLISH_ALL')
    check.assertEqual(models.read(path), changed)
    assets.activate(context, roots[torch])
    shift = tuple(roots[torch].mc_model.shift)
    roots[torch].mc_model.shift = (16, 0, 0)
    with check.assertRaisesRegex(ValueError, '放置变换'):
        _action(context, 'CHECK')
    roots[torch].mc_model.shift = shift
    _action(context, 'CHECK')
    check_torch(context, roots[torch])
    check_paint(context, roots['stonecutter'])
    scene.cursor.location = (0., 0., 0.)
    native = assets.create_root(context, 'native', kind='CUBE')
    bpy.ops.mesh.primitive_cube_add()
    cube = context.object
    assets.attach(scene, native, cube, native, 'PART')
    cube.mc_model.part_id = 'renamed'
    collision = assets.add_box(context, native, cube, 'COLLISION')
    check.assertEqual(assets.export_model(context, native).kind, 'CUBE')
    check.assertEqual(assets.export_model(context, native).collision[0].owner, 'body')
    cube.location.x += .005
    assets.snap_box(context, native, cube)
    with check.assertRaisesRegex(ValueError, '未对齐'):
        assets.export_model(context, native)
    assets.snap_box(context, native, collision)
    assets.add_light(native, cube, assets.to_blender((.25, .75, .5)))
    snapped = assets.export_model(context, native)
    check.assertEqual(snapped.kind, 'CUBE')
    check.assertEqual(snapped.collision[0].bounds, models.FULL)
    for actual, expected in zip(snapped.lights[0].offset, (-.25, .25, 0.)):
        check.assertAlmostEqual(actual, expected, places=6)
    mesh_uv.assign(context)
    check.assertEqual(len(assets.export_model(context, native).nodes[0].triangles), 12)
    for key, template in [('torch', 'TORCH'), ('stone_slab', 'SLAB')]:
        material = records.set_by_name(scene, key).material
        root = assets.from_template(context, key + '_preview', template)
        check.assertEqual(part(root, 'PART').material_slots[0].material, material)
        model = assets.export_model(context, root)
        models.validate_game_model(key, model, 'block')
        check.assertEqual(models.material_names({key: model}), {key})
    entity = assets.from_template(context, 'creature', 'ENTITY')
    with check.assertRaisesRegex(ValueError, '实体'):
        assets.export_model(context, entity)
    print('PASS: Blender', bpy.app.version_string, 'scene, bindings, paint, instances, save/load, publication')


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    args = parser.parse_args(argv)
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Use a fresh Blender background process')
    game, source = args.game.resolve(), args.models.resolve()
    previous = Path.cwd()
    with TemporaryDirectory() as temp:
        folder = Path(temp) / 'project #1'
        catalog = prepare(game, source, folder)
        try:
            exercise(bpy.context, folder, catalog, game)
        finally:
            addon.unregister()
            os.chdir(previous)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:])
