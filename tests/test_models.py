"""Pure Python MCMD validation and publication tests."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mc_pbr_manager.domain import models as m


TRI = m.Triangle('锯刃', ((0., 0., 0., 0., 0.), (1., 0., 0., 1., 0.), (0., 1., 0., 0., 1.)))
CUBE = m.Model(collision=(m.Box(m.FULL),))
LAMP = m.Light('flame', 'head', (0., .25, 0.), (1., .25, .125), 1., .125, 12., True)
CUSTOM = m.Model((m.Node('head', m.CENTER, (TRI,)),), (), (m.Box(m.FULL, 'head'),), (LAMP,))


class CodecTests(unittest.TestCase):
    def test_occupied_cells_and_hinge_are_checked_in_both_poses(self):
        panel = m.Node('panel', (3 / 32, 1., 3 / 32), (TRI,))
        door = m.Model((panel,), (m.Box((0, 0, 0, 16, 32, 3), 'panel'),),
                       cells=(1, 2, 1))
        m.validate_game_model('door', door, 'block')
        lamp = replace(LAMP, owner='panel', offset=(.5, .75, 0.))
        lit = replace(door, lights=(lamp,))
        m.validate_game_model('door', lit, 'block')
        self.assertEqual(m.decode(m.encode({'door': lit}))['door'], lit)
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

    def test_round_trip_is_deterministic_and_independent(self):
        door = replace(CUSTOM, cells=(1, 2, 1), selection=())
        original = {'stone': CUBE, 'torch': CUSTOM, 'door': door}
        data = m.encode(original)
        self.assertEqual(m.decode(data), original)
        self.assertEqual(m.encode(dict(reversed(list(original.items())))), data)
        self.assertEqual(m.material_names(original), {'锯刃'})
        self.assertIsNone(m.decode(data)['stone'].selection)
        self.assertEqual(m.decode(data)['door'].selection, ())

    def test_rejects_every_truncation_header_flags_and_trailing_data(self):
        data = m.encode({'stone': CUSTOM})
        for i in range(len(data)):
            with self.assertRaises(ValueError):
                m.decode(data[:i])
        for index in (0, 4, 6, 10, 16, 19, 20, 21, 22, 39, 40, 57, -1):
            changed = bytearray(data)
            changed[index] = 254
            with self.assertRaises(ValueError, msg=str(index)):
                m.decode(bytes(changed))
        with self.assertRaises(ValueError):
            m.decode(data + b'x')
        with self.assertRaisesRegex(ValueError, '重复'):
            m.decode(data[:8] + b'\x02\x00' + data[10:] * 2)

    def test_invalid_geometry_bindings_uv_and_lights_fail_closed(self):
        for model in [replace(CUBE, cells=(1, 0, 1)), replace(CUSTOM, nodes=CUSTOM.nodes * 2),
                      replace(CUSTOM, lights=(LAMP, LAMP)), replace(CUSTOM, tilt=float('nan')),
                      replace(CUSTOM, nodes=(replace(CUSTOM.nodes[0], triangles=()),)),
                      replace(CUBE, collision=(m.Box((0, 0, 0, 17, 1, 1)),)),
                      replace(CUSTOM, lights=(replace(LAMP, owner='gone'),)),
                      replace(CUSTOM, lights=(replace(LAMP, intensity=float('nan')),)),
                      replace(CUSTOM, lights=(replace(LAMP, offset=(0., 1., 0.)),)),
                      replace(CUSTOM, lights=(replace(LAMP, distance=17.),)),
                      replace(CUSTOM, selection=(m.Box(m.FULL, 'missing'),))]:
            with self.assertRaises(ValueError):
                m.encode({'stone': model})
        for corner in [(0., 0., 0., 0., 1.), (0., 1., 0., 1., 0.), (0., 1., 0., 1., float('inf'))]:
            tri = replace(TRI, corners=(*TRI.corners[:2], corner))
            with self.assertRaises(ValueError):
                m.validate('stone', replace(CUSTOM, nodes=(replace(CUSTOM.nodes[0], triangles=(tri,)),)))

    def test_model_keys_are_independent_of_gameplay_states(self):
        with self.assertRaisesRegex(ValueError, '方块 ID'):
            m.encode({'torch[lit=true,mount=floor]': CUSTOM})
        with self.assertRaisesRegex(ValueError, '放置变换'):
            m._validate_placement('torch', replace(CUSTOM, shift=(1., 0., 0.)))
        self.assertEqual(m.decode(m.encode({'torch': CUSTOM}))['torch'].lights[0].name, 'flame')

    def test_partial_publish_is_atomic_and_validates_the_merged_library(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'models.mcmodel'
            glass = CUBE
            states = {'glass': 'cube', 'stone': 'block', 'water': 'procedural'}
            m.write(path, {'glass': glass, 'stone': CUBE})
            m.publish(path, {'stone': CUSTOM}, states)
            self.assertEqual(m.read(path), {'glass': glass, 'stone': CUSTOM})
            previous = path.read_bytes()
            for changes in [{'stone': replace(CUBE, cells=(1, 2, 1))}, {'door': CUBE},
                            {'glass': CUSTOM}, {'water': CUBE}, {}]:
                with self.assertRaises(ValueError):
                    m.publish(path, changes, states)
            def fail():
                raise RuntimeError('SQLite failure')
            with self.assertRaises(RuntimeError):
                m.publish(path, {'stone': CUBE}, states, publish_materials=fail)
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(path.parent.iterdir()), [path])
