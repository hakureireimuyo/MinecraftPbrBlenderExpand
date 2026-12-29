"""PNG channel and orientation checks using Blender's actual image reader and writer."""
from unittest import TestCase

import bpy
import numpy as np

from mc_pbr_manager.storage import db, png
from mc_pbr_manager.storage.images import read_pixels


def check_png(folder):
    check = TestCase()
    reader = folder / 'readback.png'
    before = (len(bpy.data.scenes), len(bpy.data.images), bpy.context.scene)
    for size in (16, 32, 64, 128):
        ramp = (np.arange(size * size) % 256).astype(np.uint8).reshape(size, size, 1)
        rows = {k: ('constant', bytes(v), None) for k, v in {
            'color': (255, 128, 32), 'normal_xy': (128, 255), 'ao': (17,),
            'roughness': (34,), 'metallic': (51,), 'emissive': (128,), 'f0': (7,),
        }.items()}
        rows['height'] = db._encode_grid_u8('height', ramp)
        rows['opacity'] = db._encode_grid_u8('opacity', ramp)
        files = png.encode([dict(name='paint', resolution=size, channels=rows)])
        check.assertEqual(len(files), 6)
        for slot, expected in {
            'basecolor': (255, 128, 32, 0), 'normal': (128, 255, 128, 255),
            'orm': (17, 34, 51, 255), 'emissive': (188, 93, 21, 255),
            'height': (0, 0, 0, 255), 'f0': (7, 7, 7, 255),
        }.items():
            reader.write_bytes(files[f'textures/paint/{slot}.png'])
            image = bpy.data.images.load(str(reader), check_existing=False)
            try:
                image.colorspace_settings.name = 'Non-Color'
                image.alpha_mode = 'STRAIGHT'
                pixels = np.rint(read_pixels(image)[::-1] * 255).astype(np.uint8)
                check.assertEqual(pixels.shape, (size, size, 4))
                check.assertEqual(tuple(pixels[0, 0]), expected)
                if slot in ('basecolor', 'height'):
                    np.testing.assert_array_equal(pixels[:, :, 3 if slot == 'basecolor' else 0], ramp[:, :, 0])
            finally:
                bpy.data.images.remove(image)
    check.assertEqual(before, (len(bpy.data.scenes), len(bpy.data.images), bpy.context.scene))
