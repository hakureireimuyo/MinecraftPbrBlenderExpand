"""Pure in-memory authoring images (backed by SQLite binary blobs, zero external image files)."""
import bpy
import numpy as np

from . import channels
from .records import channel_enabled, safe_filename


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


def _desired_image_name(set_name: str, key: str) -> str:
    return "MC_{:s}_{:s}".format(safe_filename(set_name), channels.BY_KEY[key]["label"])


def _unique_image_name(base: str) -> str:
    name = base
    index = 2
    while bpy.data.images.get(name) is not None:
        name = "{:s}_{:d}".format(base, index)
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
    img.colorspace_settings.name = channels.BY_KEY[key]["colorspace"]
    img.use_fake_user = True
    write_pixels(img, array)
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
