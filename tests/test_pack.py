"""The private library and the game-owned v2 pack must never share writers."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mc_pbr_manager.storage import db, pack


def _make_material_record(
    name: str,
    resolution: int = 16,
    *,
    color: bytes = bytes([40, 160, 60]),
    use_opacity: bool = False,
    opacity_byte: int = 255,
) -> dict:
    mask = db.AUTHORING_BITS["albedo"] | db.AUTHORING_BITS["normal"]
    if use_opacity:
        mask |= db.AUTHORING_BITS["opacity"]
    ch_rows = {k: ("default", v, None) for k, v in db.NEUTRALS.items()}
    ch_rows["color"] = ("constant", color, None)
    if use_opacity and opacity_byte != 255:
        ch_rows["opacity"] = ("constant", bytes([opacity_byte]), None)
    return {
        "name": name,
        "resolution": resolution,
        "normal_mode": "HEIGHT",
        "normal_strength": 1.0,
        "enabled_mask": mask,
        "channels": ch_rows,
    }


class GamePackTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.library = Path(folder.name) / 'library #1.sqlite'
        self.path = Path(folder.name) / 'game #1.sqlite'
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executescript("""
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO meta VALUES('format_version','2'),('kind','pack');
                CREATE TABLE sqlar(name TEXT PRIMARY KEY, mode INT, mtime INT, sz INT, data BLOB);
                CREATE TABLE model_roster(state_key TEXT PRIMARY KEY, block_id TEXT, mode TEXT);
                INSERT INTO model_roster VALUES('door','door','block'), ('door[open=true]','door','block'),
                    ('glass','glass','cube'), ('water','water','procedural');
                CREATE TABLE block_roster(block_id TEXT PRIMARY KEY, sort_order INT, mode TEXT,
                                          all_material TEXT, translucent INT);
                INSERT INTO block_roster VALUES('stone',1,'all','',0),('glass',2,'all','',1),
                    ('dirt',3,'faces','',0);
                CREATE TABLE block_faces(block_id TEXT, face TEXT, material TEXT, PRIMARY KEY(block_id,face));
                INSERT INTO block_faces VALUES('dirt','bottom','existing');
            """)
        self.stone = dict(id='stone', mode='all', all='brick', faces={})
        self.glass = dict(self.stone, id='glass', all='tint')

    def test_mixed_roles_old_version_and_foreign_tables_fail_without_writes(self):
        db.save_library_materials(self.library, [_make_material_record('draft')])
        with self.assertRaisesRegex(ValueError, '制作母库'):
            db.open_writable(self.path)
        with self.assertRaisesRegex(ValueError, '新包'):
            pack.model_roster(self.library)
        missing = self.path.with_name('missing.sqlite')
        with self.assertRaisesRegex(ValueError, 'roster'):
            pack.publish(missing, 'game', {'x': b'x'})
        self.assertFalse(missing.exists())
        for sql in ["UPDATE meta SET value='1' WHERE key='format_version'",
                    "UPDATE meta SET value='2' WHERE key='format_version'; CREATE TABLE draft(x)"]:
            with closing(sqlite3.connect(self.path)) as conn:
                conn.executescript(sql)
            before = self.path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'roster'):
                pack.publish(self.path, 'game', {'x': b'x'})
            self.assertEqual(before, self.path.read_bytes())

    def test_roster_deduplicates_states_and_never_adds_local_definitions(self):
        self.assertEqual(pack.model_roster(self.path), {'door': 'block', 'glass': 'cube'})
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("INSERT INTO model_roster VALUES('bad','door','cube')")
        with self.assertRaisesRegex(ValueError, '冲突'):
            pack.model_roster(self.path)
        db.save_library_materials(self.library, [_make_material_record('brick')])
        db.upsert_library_materials(self.library, [_make_material_record('tint')])
        db.save_draft_bindings(self.library, [self.stone, dict(self.stone, id='unknown')])
        db.save_draft_bindings(self.library, [self.glass])
        db.rename_library_material(self.library, 'brick', 'brick2')
        rows, _ = pack.roster(self.path, self.library)
        self.assertEqual([(r['id'], r['all']) for r in rows], [('stone', 'brick2'), ('glass', 'tint'), ('dirt', '')])
        self.assertFalse(rows[0]['translucent'])
        self.assertTrue(rows[1]['translucent'])
        db.delete_library_material(self.library, 'brick2')
        self.assertEqual(pack.roster(self.path, self.library)[0][0]['all'], '')
        self.assertEqual([r['name'] for r in db.load_library_materials(self.library)], ['tint'])

    @patch.object(pack, 'check')
    def test_pending_wal_snapshot_and_unedited_sparse_faces(self, check):
        key = 'models/blocks/door.glb'
        files = {key: b'new', 'textures/brick/basecolor.png': b'png'}
        faces = dict(self.stone, mode='faces', faces={'top': 'brick'})
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute("INSERT INTO sqlar VALUES('prev',33188,0,3,x'010203')")
            writer.commit()

            def inspect(game, *args):
                self.assertEqual(args[:-1], ('pack', 'check', '--combine'))
                self.assertIsNone(pack.read_model(self.path, 'door'))
                self.assertEqual(pack.read_model(args[-1], 'door'), b'new')
                with pack.open_pack(args[-1]) as candidate:
                    self.assertEqual(candidate.execute('SELECT count(*) FROM sqlar').fetchone()[0], 3)
                    self.assertEqual(candidate.execute('SELECT count(*) FROM block_faces').fetchone()[0], 7)

            check.side_effect = inspect
            pack.publish(self.path, 'game', files, [faces])
            check.assert_called_once()
        self.assertEqual(pack.read_model(self.path, 'door'), b'new')
        with pack.open_pack(self.path) as conn:
            self.assertEqual(conn.execute('SELECT mode,mtime,sz,data FROM sqlar WHERE name=?', (key,)).fetchone(),
                             (0o100644, 0, 3, b'new'))
            rows = db.read_roster_rows(conn)
            self.assertEqual(rows[2]['faces'], {'bottom': 'existing'})
            self.assertEqual(rows[0]['faces']['top'], 'brick')
            self.assertEqual(list(rows[0]['faces'].values()).count(''), 5)

    def test_checker_or_sql_failure_rolls_back_all_originals_and_faces(self):
        originals = {'models/blocks/door.glb': b'glb', 'textures/brick/basecolor.png': b'png'}
        before = self.path.read_bytes()
        with patch.object(pack, 'check', side_effect=ValueError('碰撞或选取框')):
            with self.assertRaisesRegex(ValueError, '碰撞'):
                pack.publish(self.path, 'game', originals, [self.stone])
        self.assertEqual(before, self.path.read_bytes())
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("""CREATE TRIGGER fail BEFORE INSERT ON sqlar WHEN NEW.name LIKE '%.png'
                            BEGIN SELECT RAISE(ABORT,'full'); END""")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'full'):
            pack.publish(self.path, 'game', originals, [self.stone])
        self.assertEqual(before, self.path.read_bytes())

    def test_bad_opacity_does_not_clear_existing_bindings_or_publish_other_changes(self):
        records = {'tint': _make_material_record('tint', use_opacity=True, opacity_byte=120)}
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, '不透明'):
            pack.publish(self.path, 'game', {}, [self.glass, dict(self.stone, all='tint')], records)
        self.assertEqual(before, self.path.read_bytes())

    def test_texture_only_update_checks_unchanged_sparse_binding_even_with_white_alpha(self):
        records = {'existing': _make_material_record('existing', use_opacity=True)}
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'dirt: 不透明'):
            pack.publish(self.path, 'game', {'textures/existing/basecolor.png': b'png'}, records=records)
        self.assertEqual(before, self.path.read_bytes())

    def test_invalid_names_and_compressed_rows_are_rejected(self):
        for invalid in ('', '锯刃', 'a/b', 'UPPER', 'aux', 'com9', '..', 'a' * 64):
            with self.assertRaises(ValueError):
                pack.material_key(invalid)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("INSERT INTO sqlar VALUES('models/blocks/door.glb',33188,0,123,x'00')")
        with self.assertRaisesRegex(ValueError, '未压缩'):
            pack.read_model(self.path, 'door')
