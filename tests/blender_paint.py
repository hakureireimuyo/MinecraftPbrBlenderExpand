"""Exercise the actual Image Editor, preview stage and selection callbacks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import bpy

from mc_pbr_manager.domain import records
from mc_pbr_manager.storage import pack
from mc_pbr_manager.studio import assets, preview, stage
from mc_pbr_manager.ui import models

check = TestCase()


def editor(context):
    return next(a.spaces.active for a in context.screen.areas if a.type == 'IMAGE_EDITOR')


def check_target(context, name, channel):
    scene = context.scene
    item = records.active_set(scene)
    check.assertEqual((item.name, scene.mc_pbr_active_channel), (name, channel))
    image = getattr(item, channel)
    check.assertEqual(editor(context).image, image)
    check.assertEqual(item.material.node_tree.nodes.active.image, image)
    check.assertEqual(stage.preview_cube(scene).data.materials[0], item.material)


def switch_paint(context):
    scene = context.scene
    furnace = next(r for r in assets.roots(scene) if r.mc_model.key == 'furnace')
    assets.activate(context, next(o for o in assets.members(furnace) if o.mc_model.role == 'PART'))
    models.follow_active()
    stage.ensure_studio(scene)
    next(a for a in context.screen.areas if a.type == 'DOPESHEET_EDITOR').type = 'IMAGE_EDITOR'
    scene.mc_pbr_active_block_index = scene.mc_pbr_blocks.find('stone')
    scene.mc_pbr_active_index = scene.mc_pbr_sets.find('torch')
    bpy.ops.mc_pbr.paint_channel(channel='emissive')
    check_target(context, 'torch', 'emissive')

    # The previous canvas must not receive a stroke intended for the new material.
    scene.mc_pbr_active_index = scene.mc_pbr_sets.find('timber')
    check_target(context, 'timber', 'albedo')
    check.assertFalse(records.active_set(scene).use_emissive)
    bpy.ops.mc_pbr.paint_channel(channel='roughness')
    preview.focus_set_by_name(scene, 'iron')
    check_target(context, 'iron', 'roughness')
    space = editor(context)
    space.use_image_pin = True
    pinned = space.image
    scene.mc_pbr_active_index = scene.mc_pbr_sets.find('torch')
    check.assertEqual(space.image, pinned)
    space.use_image_pin = False
    space.image = bpy.data.images.new('Unrelated', 8, 8)
    unrelated = space.image
    preview.focus_set_by_name(scene, 'timber')
    check.assertEqual(space.image, unrelated)
    space.image = None
    bpy.data.images.remove(unrelated)
    bpy.ops.mc_pbr.paint_channel(channel='roughness')
    scene.mc_pbr_active_index = scene.mc_pbr_sets.find('iron')
    check.assertEqual(bpy.ops.mc_pbr.reload_roster(), {'FINISHED'})
    check_target(context, 'iron', 'roughness')
    # Paint the bottom-left texel through the editor, not through a lookup by name.
    space.image.pixels[:3] = (0.2, 0.2, 0.2)
    space.image.update()


def check_reopened_paint(context):
    # The desktop workbench's first timer tick must not count as an object selection.
    models.follow_active()
    check_target(context, 'iron', 'roughness')
    check.assertEqual(context.scene.mc_pbr_preview_target, 'SET')
    check.assertAlmostEqual(editor(context).image.pixels[0], 0.2)
    check.assertEqual(bpy.ops.mc_pbr.publish_game_db(), {'FINISHED'})
    check_target(context, 'iron', 'roughness')
    with pack.open_pack(records.game_db_abs(context.scene)) as conn, TemporaryDirectory() as temp:
        path = Path(temp) / 'orm.png'
        path.write_bytes(conn.execute(
            "SELECT data FROM sqlar WHERE name='textures/iron/orm.png'").fetchone()[0])
        image = bpy.data.images.load(str(path), check_existing=False)
        try:
            image.colorspace_settings.name = 'Non-Color'
            check.assertEqual(round(image.pixels[1] * 255), 51)
        finally:
            bpy.data.images.remove(image)
    context.scene.mc_pbr_active_block_index = context.scene.mc_pbr_blocks.find('jungle_log')
    check.assertEqual(bpy.ops.mc_pbr.reload_roster(), {'FINISHED'})
    check_target(context, 'timber', 'roughness')
    check.assertEqual(context.scene.mc_pbr_preview_target, 'BLOCK')


def originals(scene):
    with pack.open_pack(records.game_db_abs(scene)) as conn:
        return dict(conn.execute('SELECT name, data FROM sqlar'))


def check_paint_roundtrip(context, project):
    check.assertEqual(bpy.ops.mc_pbr.publish_game_db(), {'FINISHED'})
    before = originals(context.scene)
    switch_paint(context)
    check.assertEqual(bpy.ops.wm.save_as_mainfile(filepath=str(project)), {'FINISHED'})
    check.assertEqual(bpy.ops.wm.open_mainfile(filepath=str(project)), {'FINISHED'})
    check.assertEqual(originals(context.scene), before, 'Saving must not publish paint edits')
    check_reopened_paint(context)
    after = originals(context.scene)
    check.assertEqual(before.keys(), after.keys())
    check.assertEqual({key for key in before if before[key] != after[key]}, {'textures/iron/orm.png'})
