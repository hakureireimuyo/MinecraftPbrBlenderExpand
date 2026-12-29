"""Pure-Python tests for package structure, SQLite storage engine, translucency guards, and voxel stacks."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from mc_pbr_manager.domain import channels
from mc_pbr_manager.storage import db
from mc_pbr_manager.studio import stacks
from scripts import package as packager


class PackageIntegrityTests(unittest.TestCase):
    def test_all_package_modules_parse_and_resolve_relative_imports(self) -> None:
        sources = packager.iter_package_sources()
        self.assertGreaterEqual(len(sources), 18)
        packager.verify_package_sources(sources)

    def test_packager_builds_clean_deterministic_addon_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_zip = Path(tmp) / "mc_pbr_manager.zip"
            built = packager.build_zip(out_zip)
            self.assertTrue(built.is_file())
            with ZipFile(built, "r") as zf:
                names = zf.namelist()
                self.assertIn("mc_pbr_manager/__init__.py", names)
                self.assertIn("mc_pbr_manager/core.py", names)
                self.assertIn("mc_pbr_manager/domain/channels.py", names)
                self.assertIn("mc_pbr_manager/storage/db.py", names)
                self.assertIn("mc_pbr_manager/storage/pack.py", names)
                self.assertIn("mc_pbr_manager/storage/png.py", names)
                self.assertIn("mc_pbr_manager/studio/gltf.py", names)
                self.assertIn("mc_pbr_manager/studio/stage.py", names)
                self.assertIn("mc_pbr_manager/ui/workbench.py", names)
                for entry in names:
                    self.assertTrue(entry.startswith("mc_pbr_manager/"))
                    self.assertTrue(entry.endswith(".py"))
                    self.assertNotIn("__pycache__", entry)


class DomainAndStacksTests(unittest.TestCase):
    def test_nine_canonical_channels_and_face_slots(self) -> None:
        self.assertEqual(len(channels.CHANNELS), 9)
        self.assertEqual(
            channels.FACE_SLOTS,
            ("top", "bottom", "front", "back", "left", "right"),
        )
        self.assertAlmostEqual(channels.default_value("f0"), 10.0 / 255.0)
        self.assertEqual(channels.default_color("normal"), (0.5, 0.5, 1.0, 1.0))

    def test_stacks_geometry_omits_interior_coincident_quads(self) -> None:
        # 4x4x1 slab: top(16) + bottom(16) + 4 perimeter sides(4*4=16) = 48 exterior quads
        verts, faces = stacks.geometry("paving")
        self.assertEqual(len(faces), 48)
        self.assertTrue(all(len(f) == 4 for f in faces))
        self.assertGreater(len(verts), 0)


class DualSqliteStorageTests(unittest.TestCase):
    def test_schema_version_guard_and_used_color_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib_db = str(Path(tmp) / "library.sqlite")
            db.save_used_colors(lib_db, ["#aabbcc", "112233", "#AABBCC", "invalid"])
            self.assertEqual(db.load_used_colors(lib_db), ["#AABBCC", "#112233"])

            conn = db.open_writable(lib_db)
            conn.execute("UPDATE meta SET value = '99' WHERE key = 'format_version'")
            conn.commit()
            conn.close()

            with self.assertRaises(ValueError):
                db.open_readonly(lib_db)
