"""Pure in-memory authoring images (backed by SQLite binary blobs, zero external image files)."""
from __future__ import annotations

import bpy
import numpy as np

from ..domain import channels
from ..domain.records import channel_enabled, safe_filename


def read_pixels(img):
    if img is None:
        return None
    width, height = img.size
    if width <= 0 or height <= 0:
        return None
    buffer = np.empty(width * height * 4, dtype=np.float32)
    img.pixels.foreach_get(buffer)
    return buffer.reshape(height, width, 4)


def mark_image_clean(img, colorspace: str | None = None) -> None:
    """Clear Blender's `IB_BITMAPDIRTY` (`is_dirty`) flag in-memory without writing external PNGs."""
    if img is None:
        return
    if bool(getattr(img, "is_dirty", False)):
        try:
            if getattr(img, "filepath", ""):
                img.filepath = ""
            img.pack()
        except Exception:
            pass
    if colorspace:
        try:
            if img.colorspace_settings.name != colorspace:
                img.colorspace_settings.name = colorspace
        except Exception:
            pass


def is_set_dirty(item) -> bool:
    if item is None:
        return False
    for key in channels.CHANNEL_KEYS:
        img = getattr(item, key, None)
        if img is not None and bool(getattr(img, "is_dirty", False)):
            return True
    return False


def mark_set_images_clean(item) -> None:
    if item is None:
        return
    for key in channels.CHANNEL_KEYS:
        img = getattr(item, key, None)
        if img is not None:
            mark_image_clean(img, channels.BY_KEY[key]["colorspace"])


def mark_scene_images_clean(scene) -> None:
    if scene is None:
        return
    for item in getattr(scene, "mc_pbr_sets", ()):
        mark_set_images_clean(item)


def write_pixels(img, array: np.ndarray, colorspace: str | None = None):
    height, width = array.shape[:2]
    if tuple(img.size) != (width, height):
        img.scale(width, height)
    img.pixels.foreach_set(np.ascontiguousarray(array, dtype=np.float32).ravel())
    img.update()
    mark_image_clean(img, colorspace)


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


def _desired_image_name(set_name: str, key: str) -> str:
    return f"MC_{safe_filename(set_name)}_{channels.BY_KEY[key]['label']}"


def _unique_image_name(base: str) -> str:
    name = base
    index = 2
    while bpy.data.images.get(name) is not None:
        name = f"{base}_{index}"
        index += 1
    return name


def create_or_update_memory_image(set_name: str, key: str, array: np.ndarray, existing=None):
    """Create or populate a pure in-memory Blender image without any external PNG file."""
    height, width = array.shape[:2]
    img = existing
    if img is not None:
        try:
            if img.filepath:
                img.filepath = ""
        except Exception:
            img = None
    if img is None:
        name = _unique_image_name(_desired_image_name(set_name, key))
        img = bpy.data.images.new(
            name, width=width, height=height, alpha=True, float_buffer=False
        )
    cs = channels.BY_KEY[key]["colorspace"]
    img.colorspace_settings.name = cs
    img.use_fake_user = True
    write_pixels(img, array, colorspace=cs)
    return img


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
