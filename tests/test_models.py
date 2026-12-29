"""Authoring invariants that must hold before invoking the Blender exporter."""
import unittest
from dataclasses import replace

from mc_pbr_manager.domain import models as m

TRI = m.Triangle('锯刃', ((0., 0., 0., 0., 0.), (1., 0., 0., 1., 0.), (0., 1., 0., 0., 1.)))
CUBE = m.Model(collision=(m.Box(m.FULL),))
LAMP = m.Light('flame', 'head', (0., .25, 0.), (1., .25, .125), 1., .125, 12., True)
CUSTOM = m.Model((m.Node('head', m.CENTER, (TRI,)),), (), (m.Box(m.FULL, 'head'),), (LAMP,))


class ModelTests(unittest.TestCase):
    def test_occupied_cells_and_hinge_are_checked_in_both_poses(self):
        panel = m.Node('panel', (3 / 32, 1., 3 / 32), (TRI,))
        door = m.Model((panel,), (m.Box((0, 0, 0, 16, 32, 3), 'panel'),),
                       cells=(1, 2, 1))
        m.validate_game_model('door', door, 'block')
        lamp = replace(LAMP, owner='panel', offset=(.5, .75, 0.))
        lit = replace(door, lights=(lamp,))
        m.validate_game_model('door', lit, 'block')
        for invalid in [replace(door, cells=(1, 1, 1)),
                        replace(door, nodes=(replace(panel, name='wrong'),)),
                        replace(door, nodes=(replace(panel, pivot=(.5, 1., .1)),)),
                        replace(door, lights=(replace(lamp, offset=(.5, .75, .5)),)),
                        replace(door, selection=(m.Box(m.FULL),))]:
            with self.assertRaises(ValueError):
                m.validate_game_model('door', invalid, 'block')
        m.validate_game_model('bench', replace(CUSTOM, cells=(2, 1, 1)), 'block')
        with self.assertRaisesRegex(ValueError, '占格'):
            m.validate_game_model('bench', CUSTOM, 'block')

    def test_invalid_geometry_bindings_uv_and_lights_fail_closed(self):
        for model in [replace(CUBE, cells=(1, 0, 1)), replace(CUSTOM, nodes=CUSTOM.nodes * 2),
                      replace(CUSTOM, lights=(LAMP, LAMP)), replace(CUBE, selection=()),
                      replace(CUSTOM, nodes=(replace(CUSTOM.nodes[0], triangles=()),)),
                      replace(CUBE, collision=(m.Box((0, 0, 0, 17, 1, 1)),)),
                      replace(CUSTOM, lights=(replace(LAMP, owner='gone'),)),
                      replace(CUSTOM, lights=(replace(LAMP, intensity=float('nan')),)),
                      replace(CUSTOM, lights=(replace(LAMP, offset=(0., 1., 0.)),)),
                      replace(CUSTOM, lights=(replace(LAMP, distance=17.),)),
                      replace(CUSTOM, selection=(m.Box(m.FULL, 'missing'),))]:
            with self.assertRaises(ValueError):
                m.validate('stone', model)
        for corner in [(0., 0., 0., 0., 1.), (0., 1., 0., 1., 0.), (0., 1., 0., 1., float('inf'))]:
            tri = replace(TRI, corners=(*TRI.corners[:2], corner))
            with self.assertRaises(ValueError):
                m.validate('stone', replace(CUSTOM, nodes=(replace(CUSTOM.nodes[0], triangles=(tri,)),)))

    def test_model_keys_are_independent_of_gameplay_states(self):
        with self.assertRaisesRegex(ValueError, '方块 ID'):
            m.validate('torch[lit=true,mount=floor]', CUSTOM)
        for key in ['../stone', 'LPT1', 'con', 'x' * 61, '']:
            with self.assertRaises(ValueError):
                m.validate(key, CUBE)
        self.assertEqual(m.placement('stone_slab'), ((0., 8., 0.), 0.))
        with self.assertRaisesRegex(ValueError, '放置变换'):
            m._validate_placement('stone_slab', CUSTOM)

    def test_model_modes_and_reserved_names(self):
        for key, mode, model in [('stone', 'block', replace(CUBE, cells=(1, 2, 1))),
                                 ('torch', 'block', CUBE), ('water', 'procedural', CUBE),
                                 ('unknown', None, CUBE), ('glass', 'cube', CUSTOM)]:
            with self.assertRaises(ValueError):
                m.validate_game_model(key, model, mode)
        for name in ['selection', 'collision_0']:
            with self.assertRaisesRegex(ValueError, '保留前缀'):
                m.validate('stone', m.Model((replace(CUSTOM.nodes[0], name=name),)))
        m.validate_game_model('stone', CUSTOM, 'block')
        self.assertEqual(m.material_names({'stone': CUSTOM}), {'锯刃'})
