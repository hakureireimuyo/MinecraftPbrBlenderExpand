"""Pure-Python tests for package structure, SQLite storage engine, translucency guards, and voxel stacks."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile
import zlib

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mc_pbr_manager.domain import channels
from mc_pbr_manager.storage import db
from mc_pbr_manager.studio import stacks
from scripts import package as packager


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
    def test_partial_scene_saves_preserve_other_materials_drafts_and_game_only_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = str(Path(tmp) / "library #1.sqlite")
            game = str(Path(tmp) / "game #1.sqlite")
            record = _make_material_record
            db.save_library_materials(lib, [record("brick"), record("blade")])
            db.save_library_materials(lib, [record("soot")])
            db.save_library_materials(game, [record("existing")])
            stone = {"id": "stone", "mode": "all", "all": "brick", "faces": {}}
            dirt = dict(stone, id="dirt", all="soot")
            db.save_draft_bindings(lib, [stone])
            db.save_draft_bindings(lib, [dirt])
            db.save_draft_bindings(game, [dict(stone, all=""), dict(dirt, all=""),
                                          dict(stone, id="other", all="existing")])
            _, _, merged = db.load_merged_roster(game, lib)
            self.assertEqual({b["id"]: b["all"] for b in merged},
                             {"stone": "brick", "dirt": "soot", "other": "existing"})
            ok, _ = db.publish_to_game_db(lib, game, merged, mesh_materials={"blade"}, from_drafts=True)
            self.assertTrue(ok)
            self.assertEqual({r["name"] for r in db.load_library_materials(game)},
                             {"existing", "blade", "brick", "soot"})
            with self.assertRaises(ValueError):
                db.publish_mesh_materials(lib, game, {"missing"})
            conn = db.open_readonly(lib)
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM block_roster").fetchone(), (2,))
            finally:
                conn.close()
            db.delete_library_material(lib, "blade")
            self.assertEqual({r["name"] for r in db.load_library_materials(lib)}, {"brick", "soot"})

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

    def test_roster_merge_translucency_guard_and_atomic_publish(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib_db = str(Path(tmp) / "library.sqlite")
            game_db = str(Path(tmp) / "materials.sqlite")

            # 1. Simulate `minecraft roster` seeding stone (opaque) and glass (translucent).
            gconn = db.open_writable(game_db, kind="pack")
            with gconn:
                gconn.execute(
                    "INSERT INTO block_roster (block_id, sort_order, mode, all_material, translucent) "
                    "VALUES ('stone', 0, 'all', '', 0), ('glass', 1, 'all', '', 1)"
                )
            gconn.close()

            # 2. Save 3 materials in authoring library (including 1 unused draft & 1 translucent).
            records = [
                _make_material_record("stone_base", 16, color=bytes([120, 120, 125])),
                _make_material_record(
                    "tinted_glass", 16, color=bytes([180, 220, 255]), use_opacity=True, opacity_byte=140
                ),
                _make_material_record("wip_unassigned", 32, color=bytes([255, 0, 255])),
            ]
            # Add a real zlib-compressed texture channel on `stone_base.height`.
            raw_height = bytes([120 + (i % 16) for i in range(16 * 16)])
            records[0]["channels"]["height"] = (
                "texture",
                db.NEUTRALS["height"],
                zlib.compress(raw_height, 6),
            )
            db.save_library_materials(lib_db, records)

            # 3. Attempt to bind translucent material to opaque `stone` -> must be rejected!
            bad_bindings = [
                {"id": "stone", "mode": "all", "all": "tinted_glass", "translucent": False, "faces": {}},
                {"id": "glass", "mode": "all", "all": "tinted_glass", "translucent": True, "faces": {}},
            ]
            ok, msg = db.publish_to_game_db(lib_db, game_db, bad_bindings)
            self.assertTrue(ok)
            self.assertIn("拦截 1 处", msg)

            published_bad = {m["name"]: m for m in db.load_library_materials(game_db)}
            self.assertEqual(set(published_bad.keys()), {"tinted_glass"})

            # 4. Bind valid opaque material to `stone` and translucent material to `glass`.
            good_bindings = [
                {"id": "stone", "mode": "all", "all": "stone_base", "translucent": False, "faces": {}},
                {"id": "glass", "mode": "all", "all": "tinted_glass", "translucent": True, "faces": {}},
            ]
            ok2, _msg2 = db.publish_to_game_db(lib_db, game_db, good_bindings)
            self.assertTrue(ok2)

            published_good = {m["name"]: m for m in db.load_library_materials(game_db)}
            # Unassigned `wip_unassigned` stays exclusively in `library.sqlite`!
            self.assertEqual(set(published_good.keys()), {"stone_base", "tinted_glass"})
            st_height = published_good["stone_base"]["channels"]["height"]
            self.assertEqual(st_height[0], "texture")
            self.assertEqual(zlib.decompress(st_height[2]), raw_height)

            # 5. Rename & delete in `library.sqlite` cascades cleanly to draft bindings.
            db.rename_library_material(lib_db, "stone_base", "stone_polished")
            ok_merge, _, merged = db.load_merged_roster(game_db, lib_db)
            self.assertTrue(ok_merge)
            by_id = {b["id"]: b for b in merged}
            self.assertEqual(by_id["stone"]["all"], "stone_polished")

            db.delete_library_material(lib_db, "stone_polished")
            ok_merge2, _, merged2 = db.load_merged_roster(game_db, lib_db)
            self.assertTrue(ok_merge2)
            by_id2 = {b["id"]: b for b in merged2}
            self.assertEqual(by_id2["stone"]["all"], "")


if __name__ == "__main__":
    unittest.main()
