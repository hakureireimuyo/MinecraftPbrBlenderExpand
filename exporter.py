"""Pack LabPBR maps and write manifests."""
import json
import os
import numpy as np

from . import channels, png
from .records import (
    FACE_SLOTS,
    channel_enabled,
    export_root_abs,
    face_material,
    active_set,
    safe_filename,
)
from .images import channel_array, save_sources


def _channel_meta(item):
    result = []
    for key in channels.CHANNEL_KEYS:
        if channel_enabled(item, key):
            result.append("color" if key == "albedo" else key)
    return result


def _material_files(item, root: str, base: str):
    size = max(8, int(item.resolution or 32))
    albedo = channel_array(item, "albedo")
    height = channel_array(item, "height")[..., 0]
    ao = channel_array(item, "ao")[..., 0]
    roughness = np.clip(channel_array(item, "roughness")[..., 0], 0.0, 1.0)
    metallic = channel_array(item, "metallic")[..., 0]
    f0 = np.clip(channel_array(item, "f0")[..., 0], 0.0, 1.0)
    emissive = np.clip(channel_array(item, "emissive")[..., 0], 0.0, 1.0)

    normal_out = np.ones((size, size, 4), dtype=np.float32)
    normal = channel_array(item, "normal")
    normal_out[..., 0] = normal[..., 0]
    g_in = np.rint(normal[..., 1] * 255.0).astype(np.int16)
    g_out = 255 - g_in
    g_out = np.where(g_in == 128, 128, g_out)
    normal_out[..., 1] = g_out.astype(np.float32) / 255.0
    normal_out[..., 2] = ao
    normal_out[..., 3] = np.clip(height, 1.0 / 255.0, 1.0)

    smoothness = 1.0 - np.sqrt(roughness)
    spec_out = np.ones((size, size, 4), dtype=np.float32)
    spec_out[..., 0] = smoothness
    spec_out[..., 1] = np.where(metallic >= 0.5, 1.0, np.clip(f0, 0.0, 229.0 / 255.0))
    spec_out[..., 2] = 0.0
    spec_out[..., 3] = np.clip(emissive, 0.0, 254.0 / 255.0)

    os.makedirs(root, exist_ok=True)
    paths = []
    for suffix, array in (("color", albedo), ("normal", normal_out), ("pbr", spec_out)):
        path = os.path.join(root, "{:s}_{:s}.png".format(base, suffix))
        png.write_rgba(path, array)
        paths.append(path)
    return paths


def _write_material_base(item, root: str, base: str, written, written_paths):
    if base in written:
        if written[base] == item.name:
            return written_paths[base], base, False
        original = base
        index = 2
        while base in written:
            base = "{}_{}".format(original, index)
            index += 1
    paths = _material_files(item, root, base)
    written[base] = item.name
    written_paths[base] = paths
    return paths, base, True


def _write_blocks_manifest(scene, root: str, blocks_meta):
    if not blocks_meta:
        return None
    path = os.path.join(root, "blocks.json")
    payload = {"face_numbers": channels.FACE_NUMBERS, "blocks": blocks_meta}
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return path


def _write_manifest(scene, root: str, exports_meta):
    texture_sets = []
    for item in scene.mc_pbr_sets:
        texture_sets.append(
            {
                "name": item.name,
                "resolution": int(item.resolution),
                "channels": _channel_meta(item),
            }
        )
    if not texture_sets:
        return None
    path = os.path.join(root, "manifest.json")
    payload = {
        "texture_sets": texture_sets,
        "face_numbers": channels.FACE_NUMBERS,
        "exports": exports_meta,
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return path


def export_set(scene, item, root: str):
    base = "all_{:s}".format(safe_filename(item.name))
    return _material_files(item, root, base)


def export_active(scene):
    item = active_set(scene)
    if item is None:
        return []
    save_sources(scene)
    root = export_root_abs(scene)
    paths = export_set(scene, item, root)
    scene.mc_pbr_last_export = "\n".join(paths)
    scene.mc_pbr_status = "Exported {:s}".format(item.name)
    return paths


def export_all(scene):
    save_sources(scene)
    root = export_root_abs(scene)
    all_paths = []
    added = set()
    written = {}
    written_paths = {}
    exports_meta = []
    blocks_meta = []
    used_materials = set()

    def add_paths(paths):
        for path in paths:
            if path not in added:
                added.add(path)
                all_paths.append(path)

    for block in scene.mc_pbr_blocks:
        resolved = {face: face_material(scene, block, face) for face in FACE_SLOTS}
        resolved_names = {
            face: (resolved[face].name if resolved[face] is not None else "")
            for face in FACE_SLOTS
        }
        materials = [resolved[face] for face in FACE_SLOTS]
        all_same = bool(
            materials
            and materials[0] is not None
            and all(
                material is not None and material.name == materials[0].name
                for material in materials
            )
        )
        block_exports = []

        if all_same:
            material = materials[0]
            base = "all_{:s}".format(safe_filename(material.name))
            paths, used_base, _new = _write_material_base(
                material, root, base, written, written_paths
            )
            add_paths(paths)
            used_materials.add(material.name)
            block_exports.append(used_base)
            exports_meta.append(
                {
                    "file": used_base,
                    "files": {
                        "color": os.path.basename(paths[0]),
                        "normal": os.path.basename(paths[1]),
                        "pbr": os.path.basename(paths[2]),
                    },
                    "kind": "all",
                    "block": block.name,
                    "face": "all",
                    "face_number": 0,
                    "material": material.name,
                    "resolution": int(material.resolution),
                }
            )
        else:
            for face in FACE_SLOTS:
                material = resolved[face]
                if material is None:
                    continue
                number = channels.FACE_NUMBERS[face]
                base = "{}_{}".format(safe_filename(block.name), number)
                paths, used_base, _new = _write_material_base(
                    material, root, base, written, written_paths
                )
                add_paths(paths)
                used_materials.add(material.name)
                block_exports.append(used_base)
                exports_meta.append(
                    {
                        "file": used_base,
                        "files": {
                            "color": os.path.basename(paths[0]),
                            "normal": os.path.basename(paths[1]),
                            "pbr": os.path.basename(paths[2]),
                        },
                        "kind": "face",
                        "block": block.name,
                        "face": face,
                        "face_number": number,
                        "material": material.name,
                        "resolution": int(material.resolution),
                    }
                )

        blocks_meta.append(
            {
                "name": block.name,
                "mode": "faces" if block.show_faces else "all",
                "resolution": int(block.resolution),
                "all_set": block.all_set,
                "slots": {
                    "all": block.all_set,
                    "top": block.top_set,
                    "bottom": block.bottom_set,
                    "front": block.front_set,
                    "back": block.back_set,
                    "left": block.left_set,
                    "right": block.right_set,
                },
                "faces": {
                    face: resolved_names[face]
                    for face in FACE_SLOTS
                    if resolved_names[face]
                },
                "all_same": all_same,
                "exports": block_exports,
            }
        )

    for item in scene.mc_pbr_sets:
        if item.name in used_materials:
            continue
        base = "all_{:s}".format(safe_filename(item.name))
        paths, used_base, _new = _write_material_base(
            item, root, base, written, written_paths
        )
        add_paths(paths)
        exports_meta.append(
            {
                "file": used_base,
                "files": {
                    "color": os.path.basename(paths[0]),
                    "normal": os.path.basename(paths[1]),
                    "pbr": os.path.basename(paths[2]),
                },
                "kind": "standalone",
                "block": "",
                "face": "all",
                "face_number": 0,
                "material": item.name,
                "resolution": int(item.resolution),
            }
        )

    blocks_manifest = _write_blocks_manifest(scene, root, blocks_meta)
    if blocks_manifest:
        all_paths.append(blocks_manifest)
    data_manifest = _write_manifest(scene, root, exports_meta)
    if data_manifest:
        all_paths.append(data_manifest)
    scene.mc_pbr_last_export = "\n".join(all_paths)
    scene.mc_pbr_status = "Exported {:d} set(s)".format(len(scene.mc_pbr_sets))
    return all_paths
