"""Authoring image I/O, pixel conversion, and source persistence."""
import os
import traceback

import bpy
import numpy as np

from . import channels, png
from .records import (
    abs_source_dir,
    channel_enabled,
    safe_filename,
)


def _image_by_filepath(path: str):
    target = os.path.abspath(path)
    for image in bpy.data.images:
        if not image.filepath:
            continue
        try:
            if os.path.abspath(bpy.path.abspath(image.filepath)) == target:
                return image
        except Exception:
            continue
    return None


def read_pixels(img):
    if img is None:
        return None
    width, height = img.size
    if width <= 0 or height <= 0:
        return None
    buffer = np.empty(width * height * 4, dtype=np.float32)
    img.pixels.foreach_get(buffer)
    return buffer.reshape(height, width, 4)


def write_pixels(img, array: np.ndarray):
    height, width = array.shape[:2]
    if tuple(img.size) != (width, height):
        img.scale(width, height)
    img.pixels.foreach_set(np.ascontiguousarray(array, dtype=np.float32).ravel())
    img.update()


def resize_nearest(array: np.ndarray, size: int) -> np.ndarray:
    height, width = array.shape[:2]
    if (height, width) == (size, size):
        return array
    ys = np.clip((np.arange(size) + 0.5) * height / size, 0, height - 1).astype(np.int32)
    xs = np.clip((np.arange(size) + 0.5) * width / size, 0, width - 1).astype(np.int32)
    return array[ys][:, xs]


def channel_array(item, key: str) -> np.ndarray:
    size = max(8, int(item.resolution or 32))
    if not channel_enabled(item, key):
        return channels.default_array(key, size)
    img = getattr(item, key, None)
    if img is None:
        return channels.default_array(key, size)
    array = read_pixels(img)
    if array is None:
        return channels.default_array(key, size)
    return resize_nearest(array, size)


def _unique_image_name(base: str) -> str:
    name = base
    index = 2
    while bpy.data.images.get(name) is not None:
        name = "{:s}_{:d}".format(base, index)
        index += 1
    return name


def load_or_reuse_image(path: str, key: str, set_name: str):
    image = _image_by_filepath(path)
    if image is None:
        image = bpy.data.images.load(path, check_existing=False)
        image.name = _unique_image_name(
            "MC_{:s}_{:s}".format(safe_filename(set_name), channels.BY_KEY[key]["label"])
        )
    image.colorspace_settings.name = channels.BY_KEY[key]["colorspace"]
    image.use_fake_user = True
    try:
        image.filepath = bpy.path.relpath(path)
    except Exception:
        pass
    return image


def create_external_image(item, key: str, array: np.ndarray):
    source_dir = abs_source_dir(item)
    os.makedirs(source_dir, exist_ok=True)
    abs_path = os.path.join(source_dir, channels.FILE_NAMES[key])
    png.write_rgba(abs_path, array)
    img = bpy.data.images.load(abs_path, check_existing=False)
    img.name = _unique_image_name(
        "MC_{:s}_{:s}".format(safe_filename(item.name), channels.BY_KEY[key]["label"])
    )
    img.colorspace_settings.name = channels.BY_KEY[key]["colorspace"]
    img.use_fake_user = True
    try:
        img.filepath = bpy.path.relpath(abs_path)
    except Exception:
        pass
    return img


def _create_packed_image(item, key: str, array: np.ndarray):
    height, width = array.shape[:2]
    name = _unique_image_name(
        "MC_{:s}_{:s}".format(safe_filename(item.name), channels.BY_KEY[key]["label"])
    )
    img = bpy.data.images.new(name, width=width, height=height, alpha=True, float_buffer=False)
    img.colorspace_settings.name = channels.BY_KEY[key]["colorspace"]
    img.pixels.foreach_set(np.ascontiguousarray(array, dtype=np.float32).ravel())
    img.file_format = "PNG"
    img.use_fake_user = True
    img.pack()
    return img


def save_image_file(img) -> bool:
    if img is None or not img.filepath:
        return False
    array = read_pixels(img)
    if array is None:
        return False
    path = bpy.path.abspath(img.filepath)
    if not path:
        return False
    png.write_rgba(path, array)
    return True


def save_sources(scene) -> int:
    saved = 0
    for item in scene.mc_pbr_sets:
        for key in channels.CHANNEL_KEYS:
            image = getattr(item, key, None)
            if image is None or not image.filepath:
                continue
            if image.is_dirty or not os.path.exists(bpy.path.abspath(image.filepath)):
                if save_image_file(image):
                    saved += 1
    return saved


def save_all_sources() -> int:
    total = 0
    for scene in bpy.data.scenes:
        try:
            total += save_sources(scene)
        except Exception:
            traceback.print_exc()
    return total


def normal_from_height(height: np.ndarray, size: int, strength: float, directx: bool = True):
    h = height.astype(np.float32)
    dhdx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * 0.5
    dhdy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * 0.5
    nx = -dhdx * size * strength
    ny = -dhdy * size * strength
    nz = np.ones_like(nx)
    length = np.sqrt(nx * nx + ny * ny + nz * nz)
    length = np.maximum(length, 1e-8)
    nx /= length
    ny /= length
    nz /= length
    red = nx * 0.5 + 0.5
    if directx:
        green = 0.5 - 0.5 * ny
    else:
        green = ny * 0.5 + 0.5
    blue = nz * 0.5 + 0.5
    return red, green, blue
