"""Unified SQLite storage engine and raw 9-channel binary codec.

Both the authoring asset library (`library.sqlite`) and the published game
resource database (`materials.sqlite`) share the exact same SQLite schema and
top-down `u8` channel encoding (with constant folding + lossless zlib blobs).
No PNG transcoding, color-space mangling, or JSON manifests are used anywhere.
"""
from __future__ import annotations

import os
import sqlite3
import zlib

try:
    import numpy as np
except ModuleNotFoundError:  # pragma: no cover - outside Blender without numpy
    np = None  # type: ignore[assignment]

from ..domain import channels

FORMAT_VERSION = "1"

DDL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materials (
    name            TEXT PRIMARY KEY,
    resolution      INTEGER NOT NULL CHECK (resolution IN (16, 32, 64, 128)),
    normal_mode     TEXT NOT NULL DEFAULT 'HEIGHT' CHECK (normal_mode IN ('HEIGHT', 'IMAGE')),
    normal_strength REAL NOT NULL DEFAULT 1.0,
    enabled_mask    INTEGER NOT NULL DEFAULT 3
);

CREATE TABLE IF NOT EXISTS material_channels (
    material    TEXT NOT NULL REFERENCES materials(name) ON DELETE CASCADE,
    channel     TEXT NOT NULL CHECK (channel IN (
        'color', 'opacity', 'normal_xy', 'ao', 'height',
        'roughness', 'metallic', 'f0', 'emissive'
    )),
    state       TEXT NOT NULL CHECK (state IN ('default', 'constant', 'texture')),
    const_value BLOB NOT NULL,
    data_blob   BLOB,
    PRIMARY KEY (material, channel)
);

CREATE TABLE IF NOT EXISTS block_roster (
    block_id     TEXT PRIMARY KEY,
    sort_order   INTEGER NOT NULL,
    mode         TEXT NOT NULL DEFAULT 'all' CHECK (mode IN ('all', 'faces')),
    all_material TEXT NOT NULL DEFAULT '',
    translucent  INTEGER NOT NULL DEFAULT 0 CHECK (translucent IN (0, 1))
);

CREATE TABLE IF NOT EXISTS block_faces (
    block_id TEXT NOT NULL REFERENCES block_roster(block_id) ON DELETE CASCADE,
    face     TEXT NOT NULL CHECK (face IN ('top', 'bottom', 'front', 'back', 'left', 'right')),
    material TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (block_id, face)
);
"""

NEUTRALS: dict[str, bytes] = {
    "color": bytes([128, 128, 128]),
    "opacity": bytes([255]),
    "normal_xy": bytes([128, 128]),
    "ao": bytes([255]),
    "height": bytes([128]),
    "roughness": bytes([128]),
    "metallic": bytes([0]),
    "f0": bytes([10]),
    "emissive": bytes([0]),
}

AUTHORING_BITS: dict[str, int] = {
    "albedo": 1,
    "normal": 2,
    "height": 4,
    "ao": 8,
    "roughness": 16,
    "metallic": 32,
    "f0": 64,
    "emissive": 128,
    "opacity": 256,
}


def mask_from_set(item) -> int:
    mask = AUTHORING_BITS["albedo"]
    for key, bit in AUTHORING_BITS.items():
        if key == "albedo":
            continue
        if bool(getattr(item, f"use_{key}", False)):
            mask |= bit
    return mask


def enabled_keys_from_mask(mask: int) -> set[str]:
    result = {"albedo"}
    for key, bit in AUTHORING_BITS.items():
        if mask & bit:
            result.add(key)
    return result


def _ensure_roster_translucent_column(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(block_roster)")}
    if "translucent" not in cols:
        conn.execute(
            "ALTER TABLE block_roster ADD COLUMN translucent INTEGER NOT NULL DEFAULT 0 CHECK (translucent IN (0, 1))"
        )


def open_writable(path: str, kind: str = "library") -> sqlite3.Connection:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        has_meta = conn.execute(
            "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta')"
        ).fetchone()[0]
        if has_meta:
            verify_version(conn, path)
        conn.executescript(DDL)
        _ensure_roster_translucent_column(conn)
        if not has_meta:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES ('format_version', ?)",
                (FORMAT_VERSION,),
            )
        conn.execute(
            "INSERT OR IGNORE INTO meta (key, value) VALUES ('kind', ?)",
            (kind,),
        )
        verify_version(conn, path)
        return conn
    except Exception:
        conn.close()
        raise


def open_readonly(path: str) -> sqlite3.Connection:
    uri = "file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        verify_version(conn, path)
        return conn
    except Exception:
        conn.close()
        raise


def verify_version(conn: sqlite3.Connection, path: str) -> None:
    row = conn.execute(
        "SELECT value FROM meta WHERE key = 'format_version'"
    ).fetchone()
    if not row or row[0] != FORMAT_VERSION:
        got = row[0] if row else "missing"
        raise ValueError(f"{path}: 不支持的 SQLite 材质库版本 {got}（需要 {FORMAT_VERSION}）")


def _encode_grid_u8(channel: str, grid_topdown) -> tuple[str, bytes, bytes | None]:
    """Encode a top-down (N, N, K) uint8 array with constant folding or lossless zlib."""
    if np is None:
        raise RuntimeError("numpy is required to encode pixel arrays")
    neutral = NEUTRALS[channel]
    k = len(neutral)
    contiguous = np.ascontiguousarray(grid_topdown, dtype=np.uint8)
    first = contiguous[0, 0]
    if np.all(contiguous == first):
        cbytes = first.tobytes()
        assert len(cbytes) == k
        return ("default" if cbytes == neutral else "constant"), cbytes, None
    raw = contiguous.tobytes()
    assert len(raw) == contiguous.shape[0] * contiguous.shape[1] * k
    return "texture", neutral, zlib.compress(raw, 6)


def _decode_grid_u8(channel: str, resolution: int, row: tuple[str, bytes, bytes | None] | None):
    """Decode a SQLite channel row into a top-down (N, N, K) uint8 array."""
    if np is None:
        raise RuntimeError("numpy is required to decode pixel arrays")
    neutral = NEUTRALS[channel]
    k = len(neutral)
    if row is None:
        arr = np.frombuffer(neutral, dtype=np.uint8)
        return np.broadcast_to(arr, (resolution, resolution, k)).copy()
    state, const_val, blob = row
    if state in ("default", "constant") or blob is None:
        val = bytes(const_val) if const_val and len(const_val) == k else neutral
        arr = np.frombuffer(val, dtype=np.uint8)
        return np.broadcast_to(arr, (resolution, resolution, k)).copy()
    raw = zlib.decompress(blob)
    expected = resolution * resolution * k
    if len(raw) != expected:
        raise ValueError(f"Channel {channel} byte length {len(raw)} != {expected}")
    return np.frombuffer(raw, dtype=np.uint8).reshape((resolution, resolution, k)).copy()


def encode_authoring_channels(size: int, enabled_keys: set[str], bottom_up_arrays: dict):
    """Convert Blender bottom-up float32 RGBA arrays into 9 canonical SQLite channel rows."""
    if np is None:
        raise RuntimeError("numpy is required to encode authoring channels")

    def to_topdown_u8(key: str):
        if key != "albedo" and key not in enabled_keys:
            return None
        arr = bottom_up_arrays.get(key)
        if arr is None:
            return None
        return np.rint(np.clip(arr[::-1], 0.0, 1.0) * 255.0).astype(np.uint8)

    result = {}
    albedo = to_topdown_u8("albedo")
    if albedo is not None:
        result["color"] = _encode_grid_u8("color", albedo[..., :3])
    else:
        result["color"] = ("default", NEUTRALS["color"], None)

    opacity = to_topdown_u8("opacity")
    if opacity is not None:
        result["opacity"] = _encode_grid_u8("opacity", opacity[..., 0:1])
    else:
        result["opacity"] = ("default", NEUTRALS["opacity"], None)

    normal = to_topdown_u8("normal")
    if normal is not None:
        result["normal_xy"] = _encode_grid_u8("normal_xy", normal[..., :2])
    else:
        result["normal_xy"] = ("default", NEUTRALS["normal_xy"], None)

    for key in ("height", "ao", "roughness", "metallic", "f0", "emissive"):
        grid = to_topdown_u8(key)
        if grid is not None:
            result[key] = _encode_grid_u8(key, grid[..., 0:1])
        else:
            result[key] = ("default", NEUTRALS[key], None)
    return result


def decode_authoring_arrays(resolution: int, channel_rows: dict[str, tuple]) -> dict:
    """Convert 9 SQLite channel rows into 9 bottom-up float32 (N, N, 4) arrays for Blender painting."""
    if np is None:
        raise RuntimeError("numpy is required to decode authoring channels")
    color = _decode_grid_u8("color", resolution, channel_rows.get("color"))[::-1].astype(np.float32) / 255.0
    albedo = np.concatenate((color, np.ones((resolution, resolution, 1), dtype=np.float32)), axis=-1)

    n_xy_u8 = _decode_grid_u8("normal_xy", resolution, channel_rows.get("normal_xy"))[::-1]
    n_rg = n_xy_u8.astype(np.float32) / 255.0
    nx = (n_xy_u8[..., 0].astype(np.float32) - 128.0) / 127.0
    ny = (n_xy_u8[..., 1].astype(np.float32) - 128.0) / 127.0
    nz = np.sqrt(np.maximum(0.0, 1.0 - nx * nx - ny * ny)) * 0.5 + 0.5
    normal = np.ones((resolution, resolution, 4), dtype=np.float32)
    normal[..., :2] = n_rg
    normal[..., 2] = nz

    arrays = {"albedo": albedo, "normal": normal}
    for key in ("opacity", "height", "ao", "roughness", "metallic", "f0", "emissive"):
        val = _decode_grid_u8(key, resolution, channel_rows.get(key))[::-1, :, 0].astype(np.float32) / 255.0
        rgba = np.ones((resolution, resolution, 4), dtype=np.float32)
        rgba[..., 0] = val
        rgba[..., 1] = val
        rgba[..., 2] = val
        arrays[key] = rgba
    return arrays


def load_library_materials(lib_path: str) -> list[dict]:
    if not os.path.isfile(lib_path):
        return []
    conn = open_readonly(lib_path)
    try:
        mats = conn.execute(
            "SELECT name, resolution, normal_mode, normal_strength, enabled_mask FROM materials ORDER BY rowid"
        ).fetchall()
        result = []
        for name, res, nmode, nstrength, mask in mats:
            rows = conn.execute(
                "SELECT channel, state, const_value, data_blob FROM material_channels WHERE material = ?",
                (name,),
            ).fetchall()
            ch_map = {ch: (st, bytes(cv), bytes(blob) if blob is not None else None) for ch, st, cv, blob in rows}
            result.append(
                {
                    "name": name,
                    "resolution": int(res),
                    "normal_mode": nmode,
                    "normal_strength": float(nstrength),
                    "enabled_mask": int(mask),
                    "channels": ch_map,
                }
            )
        return result
    finally:
        conn.close()


def _normalize_hex_tokens(raw: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for part in (raw or "").replace(",", " ").split():
        token = part.strip().upper()
        if token.startswith("#"):
            token = token[1:]
        if len(token) == 6 and all(ch in "0123456789ABCDEF" for ch in token):
            norm = f"#{token}"
            if norm not in seen:
                seen.add(norm)
                result.append(norm)
    return result


def load_used_colors(lib_path: str) -> list[str] | None:
    """Return persisted `#RRGGBB` history from `library.sqlite`, or None if never stored."""
    if not os.path.isfile(lib_path):
        return None
    conn = open_readonly(lib_path)
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'used_colors'"
        ).fetchone()
        if row is None:
            return None
        return _normalize_hex_tokens(row[0])
    finally:
        conn.close()


def save_used_colors(lib_path: str, colors: list[str]) -> None:
    """Persist `#RRGGBB` swatch history inside `library.sqlite` meta table."""
    cleaned = _normalize_hex_tokens(" ".join(colors))
    if not cleaned and not os.path.isfile(lib_path):
        return
    conn = open_writable(lib_path, kind="library")
    try:
        with conn:
            conn.execute(
                """INSERT INTO meta (key, value) VALUES ('used_colors', ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                (",".join(cleaned),),
            )
    finally:
        conn.close()


def _upsert_material_rows(conn: sqlite3.Connection, records: list[dict]) -> None:
    for rec in records:
        name = rec["name"]
        conn.execute(
            """INSERT INTO materials (name, resolution, normal_mode, normal_strength, enabled_mask)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET
                   resolution = excluded.resolution,
                   normal_mode = excluded.normal_mode,
                   normal_strength = excluded.normal_strength,
                   enabled_mask = excluded.enabled_mask""",
            (
                name,
                int(rec["resolution"]),
                rec["normal_mode"],
                float(rec["normal_strength"]),
                int(rec["enabled_mask"]),
            ),
        )
        for ch, (state, cval, blob) in rec["channels"].items():
            conn.execute(
                """INSERT INTO material_channels (material, channel, state, const_value, data_blob)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(material, channel) DO UPDATE SET
                       state = excluded.state,
                       const_value = excluded.const_value,
                       data_blob = excluded.data_blob""",
                (name, ch, state, cval, blob),
            )


def upsert_library_materials(lib_path: str, records: list[dict]) -> None:
    """Incrementally persist modified material records without rewriting unchanged materials."""
    if not records:
        return
    conn = open_writable(lib_path, kind="library")
    try:
        with conn:
            _upsert_material_rows(conn, records)
    finally:
        conn.close()


def save_library_materials(
    lib_path: str,
    records: list[dict],
    used_colors: list[str] | None = None,
) -> None:
    conn = open_writable(lib_path, kind="library")
    try:
        with conn:
            keep = {r["name"] for r in records}
            existing = {row[0] for row in conn.execute("SELECT name FROM materials")}
            for stale in existing - keep:
                conn.execute("DELETE FROM materials WHERE name = ?", (stale,))
            _upsert_material_rows(conn, records)
            if used_colors is not None:
                cleaned = _normalize_hex_tokens(" ".join(used_colors))
                conn.execute(
                    """INSERT INTO meta (key, value) VALUES ('used_colors', ?)
                       ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                    (",".join(cleaned),),
                )
    finally:
        conn.close()


def rename_library_material(lib_path: str, old_name: str, new_name: str) -> None:
    if not os.path.isfile(lib_path) or old_name == new_name:
        return
    conn = open_writable(lib_path, kind="library")
    try:
        with conn:
            row = conn.execute(
                "SELECT resolution, normal_mode, normal_strength, enabled_mask FROM materials WHERE name = ?",
                (old_name,),
            ).fetchone()
            if row is None:
                return
            conn.execute(
                "INSERT INTO materials (name, resolution, normal_mode, normal_strength, enabled_mask) VALUES (?, ?, ?, ?, ?)",
                (new_name, *row),
            )
            conn.execute(
                "UPDATE material_channels SET material = ? WHERE material = ?",
                (new_name, old_name),
            )
            conn.execute("DELETE FROM materials WHERE name = ?", (old_name,))
            conn.execute(
                "UPDATE block_roster SET all_material = ? WHERE all_material = ?",
                (new_name, old_name),
            )
            conn.execute(
                "UPDATE block_faces SET material = ? WHERE material = ?",
                (new_name, old_name),
            )
    finally:
        conn.close()


def delete_library_material(lib_path: str, name: str) -> None:
    if not os.path.isfile(lib_path):
        return
    conn = open_writable(lib_path, kind="library")
    try:
        with conn:
            conn.execute("DELETE FROM materials WHERE name = ?", (name,))
            conn.execute(
                "UPDATE block_roster SET all_material = '' WHERE all_material = ?",
                (name,),
            )
            conn.execute(
                "DELETE FROM block_faces WHERE material = ?",
                (name,),
            )
    finally:
        conn.close()


def _read_roster_rows(conn: sqlite3.Connection) -> list[dict]:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(block_roster)")}
    has_trans = "translucent" in cols
    faces_by_block: dict[str, dict[str, str]] = {}
    for bid, face, mat in conn.execute("SELECT block_id, face, material FROM block_faces"):
        faces_by_block.setdefault(bid, {})[face] = mat or ""
    if has_trans:
        rows = conn.execute(
            "SELECT block_id, sort_order, mode, all_material, translucent FROM block_roster ORDER BY sort_order, block_id"
        ).fetchall()
    else:
        rows = [
            (*r, 0)
            for r in conn.execute(
                "SELECT block_id, sort_order, mode, all_material FROM block_roster ORDER BY sort_order, block_id"
            ).fetchall()
        ]
    return [
        {
            "id": bid,
            "sort_order": int(order),
            "mode": mode or "all",
            "all": all_mat or "",
            "translucent": bool(trans),
            "faces": faces_by_block.get(bid, {}),
        }
        for bid, order, mode, all_mat, trans in rows
    ]


def save_draft_bindings(lib_path: str, blocks: list[dict]) -> None:
    """Persist working block-to-material assignments inside library.sqlite without touching game DB."""
    if not blocks and not os.path.isfile(lib_path):
        return
    conn = open_writable(lib_path, kind="library")
    try:
        with conn:
            conn.execute("DELETE FROM block_faces")
            conn.execute("DELETE FROM block_roster")
            for idx, b in enumerate(blocks):
                conn.execute(
                    "INSERT INTO block_roster (block_id, sort_order, mode, all_material, translucent) VALUES (?, ?, ?, ?, ?)",
                    (b["id"], idx, b["mode"], b["all"], int(bool(b.get("translucent", False)))),
                )
                for face, mat in b["faces"].items():
                    if face in channels.FACE_SLOTS and mat:
                        conn.execute(
                            "INSERT INTO block_faces (block_id, face, material) VALUES (?, ?, ?)",
                            (b["id"], face, mat),
                        )
    finally:
        conn.close()


def load_merged_roster(game_path: str, lib_path: str, *, prefer_game: bool = False) -> tuple[bool, str, list[dict]]:
    """Read official block IDs from game DB (`materials.sqlite`), overlaying local drafts from `library.sqlite`."""
    if not os.path.isfile(game_path):
        return False, f"未找到游戏资源库: {game_path}（请先运行 minecraft roster）", []
    try:
        game_conn = open_readonly(game_path)
        try:
            game_blocks = _read_roster_rows(game_conn)
        finally:
            game_conn.close()
    except Exception as exc:
        return False, f"读取游戏资源库失败: {exc}", []

    draft_by_id: dict[str, dict] = {}
    if not prefer_game and os.path.isfile(lib_path):
        try:
            lib_conn = open_readonly(lib_path)
            try:
                draft_by_id = {b["id"]: b for b in _read_roster_rows(lib_conn)}
            finally:
                lib_conn.close()
        except Exception:
            draft_by_id = {}

    merged = []
    for gb in game_blocks:
        bid = gb["id"]
        if bid in draft_by_id:
            d = draft_by_id[bid]
            merged.append(
                {
                    "id": bid,
                    "sort_order": gb["sort_order"],
                    "mode": d["mode"],
                    "all": d["all"],
                    "translucent": gb["translucent"],
                    "faces": dict(d["faces"]),
                }
            )
        else:
            merged.append(gb)
    return True, "", merged


def _record_uses_opacity(rec: dict) -> bool:
    if int(rec.get("enabled_mask", 0)) & AUTHORING_BITS["opacity"]:
        return True
    op_row = rec.get("channels", {}).get("opacity")
    return bool(op_row and op_row[0] != "default")


def publish_to_game_db(lib_path: str, game_path: str, blocks: list[dict]) -> tuple[bool, str]:
    """Atomically publish roster face bindings and referenced material binary blobs to `materials.sqlite`."""
    if not os.path.isfile(lib_path):
        return False, f"资产库尚不存在: {lib_path}"
    if not os.path.isfile(game_path):
        return False, f"未找到游戏资源库: {game_path}（请先在游戏项目运行 minecraft roster）"

    lib_materials = {m["name"]: m for m in load_library_materials(lib_path)}
    by_id = {b["id"]: b for b in blocks}

    game_conn = open_writable(game_path, kind="pack")
    missing_refs = []
    rejected_opaque = []
    bound_blocks = 0
    used_materials: set[str] = set()

    try:
        with game_conn:
            game_roster = game_conn.execute(
                "SELECT block_id, translucent FROM block_roster ORDER BY sort_order, block_id"
            ).fetchall()
            if not game_roster:
                return False, "游戏资源库中还没有方块名单，请先运行 minecraft roster"

            for bid, is_trans in game_roster:
                allow_trans = bool(is_trans)
                b = by_id.get(bid)
                if b is None:
                    continue
                mode = b["mode"] if b["mode"] in ("all", "faces") else "all"
                all_mat = (b["all"] or "").strip()
                if mode == "all":
                    if all_mat and all_mat not in lib_materials:
                        missing_refs.append(f"{bid}.all -> {all_mat}")
                        all_mat = ""
                    elif all_mat and not allow_trans and _record_uses_opacity(lib_materials[all_mat]):
                        rejected_opaque.append(f"{bid}.all -> {all_mat}")
                        all_mat = ""
                    game_conn.execute(
                        "UPDATE block_roster SET mode = 'all', all_material = ? WHERE block_id = ?",
                        (all_mat, bid),
                    )
                    game_conn.execute("DELETE FROM block_faces WHERE block_id = ?", (bid,))
                    if all_mat:
                        bound_blocks += 1
                        used_materials.add(all_mat)
                else:
                    if all_mat and (
                        all_mat not in lib_materials
                        or (not allow_trans and _record_uses_opacity(lib_materials[all_mat]))
                    ):
                        all_mat = ""
                    valid_faces: dict[str, str] = {}
                    any_face = False
                    for face in channels.FACE_SLOTS:
                        fmat = (b["faces"].get(face) or "").strip()
                        if fmat and fmat not in lib_materials:
                            missing_refs.append(f"{bid}.{face} -> {fmat}")
                            fmat = ""
                        elif fmat and not allow_trans and _record_uses_opacity(lib_materials[fmat]):
                            rejected_opaque.append(f"{bid}.{face} -> {fmat}")
                            fmat = ""
                        valid_faces[face] = fmat
                        if fmat:
                            any_face = True
                            used_materials.add(fmat)
                    game_conn.execute(
                        "UPDATE block_roster SET mode = 'faces', all_material = ? WHERE block_id = ?",
                        (all_mat, bid),
                    )
                    game_conn.execute("DELETE FROM block_faces WHERE block_id = ?", (bid,))
                    if any_face:
                        bound_blocks += 1
                        for face, fmat in valid_faces.items():
                            # Explicit '' row marks cleared faces on partially bound multi-face blocks.
                            game_conn.execute(
                                "INSERT INTO block_faces (block_id, face, material) VALUES (?, ?, ?)",
                                (bid, face, fmat),
                            )

            for (all_m,) in game_conn.execute(
                "SELECT all_material FROM block_roster WHERE mode = 'all' AND TRIM(all_material) <> ''"
            ):
                if all_m in lib_materials:
                    used_materials.add(all_m)
            for (face_m,) in game_conn.execute(
                "SELECT material FROM block_faces WHERE TRIM(material) <> ''"
            ):
                if face_m in lib_materials:
                    used_materials.add(face_m)

            existing_mats = {r[0] for r in game_conn.execute("SELECT name FROM materials")}
            for stale in existing_mats - used_materials:
                game_conn.execute("DELETE FROM materials WHERE name = ?", (stale,))

            for mname in sorted(used_materials):
                rec = lib_materials[mname]
                game_conn.execute(
                    """INSERT INTO materials (name, resolution, normal_mode, normal_strength, enabled_mask)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(name) DO UPDATE SET
                           resolution = excluded.resolution,
                           normal_mode = excluded.normal_mode,
                           normal_strength = excluded.normal_strength,
                           enabled_mask = excluded.enabled_mask""",
                    (
                        mname,
                        rec["resolution"],
                        rec["normal_mode"],
                        rec["normal_strength"],
                        rec["enabled_mask"],
                    ),
                )
                for ch, (state, cval, blob) in rec["channels"].items():
                    game_conn.execute(
                        """INSERT INTO material_channels (material, channel, state, const_value, data_blob)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(material, channel) DO UPDATE SET
                               state = excluded.state,
                               const_value = excluded.const_value,
                               data_blob = excluded.data_blob""",
                        (mname, ch, state, cval, blob),
                    )
    finally:
        game_conn.close()

    save_draft_bindings(lib_path, blocks)
    msg = f"已发布到游戏资源库: {bound_blocks} 个方块、{len(used_materials)} 套材质"
    if missing_refs:
        msg += f"（清理 {len(missing_refs)} 处失效材质引用）"
    if rejected_opaque:
        msg += f"（拦截 {len(rejected_opaque)} 处不透明方块对半透明材质的绑定）"
    return True, msg
