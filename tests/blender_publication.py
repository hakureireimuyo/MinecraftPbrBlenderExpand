"""Round trips and transactional failure checks against a real v2 game pack."""
import sqlite3
import subprocess
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import bpy

from mc_pbr_manager.domain import models, publication, records
from mc_pbr_manager.storage import pack
from mc_pbr_manager.storage.images import read_pixels, write_pixels
from mc_pbr_manager.studio import assets, gltf, gltf_import, mesh_uv
from mc_pbr_manager.ui.models import _action
from scripts.build_examples import model_signature

check = TestCase()


def part(root, role, name=None):
    return next(o for o in assets.members(root) if o.mc_model.role == role
                and (name is None or o.mc_model.part_id == name))


def check_publication(context, folder, roots, game):
    scene = context.scene
    path = Path(records.game_db_abs(scene))
    publication.publish_materials(scene)
    with pack.open_pack(path) as conn:
        names = {r[0] for r in conn.execute('SELECT name FROM sqlar')}
        check.assertIn('textures/torch/normal.png', names)
        check.assertNotIn('textures/edge/basecolor.png', names)
    empty = bpy.data.scenes.new('No matching library')
    try:
        empty.mc_pbr_library_db = str(folder / 'missing.sqlite')
        empty.mc_pbr_game_db = str(path)
        with check.assertRaisesRegex(ValueError, '避免用起始色覆盖'):
            mesh_uv.template_material(empty, 'torch')
        check.assertFalse(empty.mc_pbr_sets[:])
    finally:
        bpy.data.scenes.remove(empty)
    part(roots['furnace'], 'LIGHT').data.energy = 57.
    for key in ('furnace', 'torch', 'stone_slab', 'door', 'bench'):
        assets.activate(context, roots[key])
        check.assertEqual(bpy.ops.mc_pbr.model(action='PUBLISH'), {'FINISHED'})
        check.assertEqual(context.scene, scene)
        check.assertEqual(context.active_object, roots[key])
        loaded = assets.load_model(scene, key)
        original = assets.export_model(context, roots[key])
        check.assertEqual(model_signature(loaded), model_signature(original), key)
    check.assertAlmostEqual(assets.load_model(scene, 'furnace').lights[0].intensity, .57, places=5)
    flame = assets.load_model(scene, 'torch').lights[0]
    check.assertEqual((flame.name, flame.owner, flame.distance, flame.shadows), ('flame', 'body', 14., True))
    check.assertAlmostEqual(flame.intensity, .93, places=5)
    check.assertAlmostEqual(flame.radius, .1, places=5)
    check.assertEqual(flame.offset, (0., 4.5 / 16, 0.))
    with pack.open_pack(path) as conn:
        names = {r[0] for r in conn.execute('SELECT name FROM sqlar')}
        check.assertNotIn('textures/edge/basecolor.png', names)
        check.assertIn('textures/timber/basecolor.png', names)
        check.assertEqual(conn.execute("SELECT count(*) FROM sqlar WHERE name LIKE '%.glb'").fetchone()[0], 5)
    before = path.read_bytes()
    with check.assertRaisesRegex(ValueError, '名单'):
        _action(context, 'PUBLISH_ALL')
    # A registered name does not authorize the draft's half-height collision.
    cutter = roots['stonecutter']
    assets.activate(context, cutter)
    _action(context, 'DRAFT')
    draft = folder / 'drafts/stonecutter.glb'
    check.assertEqual(len(gltf_import.read('stonecutter', draft, draft=True).selection), 2)
    prior = draft.read_bytes()
    for broken in (b'glTF', b'not a model', prior[:-1], prior + b'x'):
        with check.assertRaisesRegex(ValueError, 'stonecutter.glb'):
            gltf_import.read('stonecutter', broken, draft=True)
    with check.assertRaisesRegex(ValueError, '不能无损恢复'):
        gltf_import.read('stonecutter', prior)
    bench = assets.export_model(context, roots['bench'])
    wide = folder / 'drafts/wide.glb'
    gltf.export(context, 'wide', bench, draft=wide)
    check.assertEqual(model_signature(gltf_import.read('wide', wide, draft=True)), model_signature(bench))
    data = (bpy.data.scenes, bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.lights)
    counts = list(map(len, data))
    with patch.object(gltf.ExportExtension, 'gather_gltf_extensions_hook', return_value=None):
        with check.assertRaisesRegex(ValueError, 'GLB'):
            _action(context, 'DRAFT')
    check.assertEqual(prior, draft.read_bytes())
    check.assertEqual(list(map(len, data)), counts)
    check.assertEqual((context.scene, context.active_object), (scene, cutter))
    cutter.mc_model.key = 'obsidian'
    with check.assertRaisesRegex(ValueError, '碰撞或选取框'):
        _action(context, 'PUBLISH')
    cutter.mc_model.key = 'stonecutter'
    check.assertEqual(path.read_bytes(), before)
    # A new slot on a real cube must have explicit glTF references, not a name-only fake.
    body = part(roots['stone'], 'PART')
    assets.activate(context, body)
    scene.mc_pbr_active_index = scene.mc_pbr_sets.find('edge')
    mesh_uv.assign(context)
    edge = records.active_set(scene)
    for channel in ('height', 'f0'):
        setattr(edge, 'use_' + channel, True)
        image = getattr(edge, channel)
        pixels = read_pixels(image)
        pixels[0, 0, :3] = 1.
        write_pixels(image, pixels)
        with check.assertRaisesRegex(ValueError, '不能表达高度或独立 F0'):
            _action(context, 'PUBLISH')
        check.assertEqual(path.read_bytes(), before)
        setattr(edge, 'use_' + channel, False)
    _action(context, 'PUBLISH')
    exported = folder / 'exported'
    subprocess.run([game, 'pack', 'export-model', exported, 'models/blocks/stone.glb', path], check=True)
    check.assertEqual({p.stem for p in (exported / 'textures/edge').glob('*.png')},
                      {'basecolor', 'normal', 'orm', 'emissive'})
    check.assertEqual((exported / 'models/blocks/stone.glb').read_bytes(), pack.read_model(path, 'stone'))
    check.assertEqual(models.material_names({'stone': assets.load_model(scene, 'stone')}), {'edge'})
    original = pack.read_model(path, 'stone')
    with check.assertRaisesRegex(ValueError, '不能无损恢复'):
        gltf_import.read('stone', original.replace(b'edge/normal.png', b'else/normal.png'))
    # Leave a commit in WAL while the plugin takes its in-transaction validation snapshot.
    with sqlite3.connect(path) as writer:
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute("UPDATE block_roster SET all_material='missing' WHERE block_id='dirt'")
        writer.commit()
        with check.assertRaisesRegex(ValueError, 'missing'):
            _action(context, 'PUBLISH')
        writer.execute("UPDATE block_roster SET all_material='brick' WHERE block_id='dirt'")
        writer.commit()
        _action(context, 'PUBLISH')
    writer.close()
    subprocess.run([game, 'pack', 'check', '--combine', path], check=True)
