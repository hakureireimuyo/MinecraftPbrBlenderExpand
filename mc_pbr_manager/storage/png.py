"""Turn private paint channels into standard, top-down PNG originals using Blender."""
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
import numpy as np

from . import db


def _emission(color, strength):
    srgb = color.astype(np.float64) / 255
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)
    lit = linear * (strength / 255)
    encoded = np.where(lit <= .0031308, 12.92 * lit, 1.055 * lit ** (1 / 2.4) - .055)
    return np.rint(encoded * 255).astype(np.uint8)


def samples(record):
    n = record['resolution']
    if n not in (16, 32, 64, 128):
        raise ValueError(f"{record['name']} 的分辨率 {n} 不受支持")
    grids = {k: db._decode_grid_u8(k, n, record['channels'].get(k)) for k in db.NEUTRALS}
    xy = grids['normal_xy']
    slope = (xy.astype(np.float64) - 128) / 127
    z = np.sqrt(np.maximum(0, 1 - (slope ** 2).sum(axis=2, keepdims=True)))
    return {
        'basecolor': np.concatenate((grids['color'], grids['opacity']), axis=2),
        'normal': np.concatenate((xy, np.rint(128 + 127 * z).astype(np.uint8)), axis=2),
        'orm': np.concatenate([grids[k] for k in ('ao', 'roughness', 'metallic')], axis=2),
        'emissive': _emission(grids['color'], grids['emissive']),
        'height': grids['height'],
        'f0': grids['f0'],
    }


def encode(records):
    """Always replace a complete set: disabling a channel must neutralize its old PNG."""
    if not records:
        return {}
    scene = bpy.data.scenes.new('MC PNG')
    files = {}
    try:
        scene.view_settings.view_transform = 'Raw'
        scene.render.dither_intensity = 0
        settings = scene.render.image_settings
        settings.file_format, settings.color_depth = 'PNG', '8'
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'channel.png'
            for record in records:
                n = record['resolution']
                # Blender's float buffers store premultiplied color; use a byte buffer
                # to keep even RGB beneath completely transparent texels intact.
                image = bpy.data.images.new('MC PNG', n, n, alpha=True, float_buffer=False, is_data=True)
                try:
                    image.alpha_mode = 'STRAIGHT'
                    for slot, grid in samples(record).items():
                        width = grid.shape[2]
                        settings.color_mode = {1: 'BW', 3: 'RGB', 4: 'RGBA'}[width]
                        rgba = np.ones((n, n, 4), dtype=np.float32)
                        rgba[:, :, :max(3, width)] = grid[::-1] / 255
                        image.pixels.foreach_set(rgba.ravel())
                        image.update()
                        image.save_render(str(path), scene=scene)
                        files[f"textures/{record['name']}/{slot}.png"] = path.read_bytes()
                        path.unlink()
                finally:
                    bpy.data.images.remove(image)
    finally:
        bpy.data.scenes.remove(scene)
    return files
