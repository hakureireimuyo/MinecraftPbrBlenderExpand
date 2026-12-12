"""Small deterministic RGBA PNG writer used for source images and exports."""
import os
import struct
import zlib

import numpy as np


def write_rgba(path: str, rgba: np.ndarray) -> None:
    """Write a bottom-up RGBA float array as an 8-bit RGBA PNG."""
    if rgba.ndim != 3 or rgba.shape[2] != 4:
        raise ValueError("rgba must have shape (h, w, 4)")
    height, width = rgba.shape[:2]
    if height <= 0 or width <= 0:
        raise ValueError("rgba must not be empty")

    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)

    top_down = np.clip(rgba[::-1], 0.0, 1.0)
    data = np.rint(top_down * 255.0).astype(np.uint8)
    raw = np.empty((height, 1 + width * 4), dtype=np.uint8)
    raw[:, 0] = 0  # filter type: none
    raw[:, 1:] = data.reshape(height, width * 4)
    compressed = zlib.compress(raw.tobytes(), 6)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return b"".join(
            (
                struct.pack(">I", len(payload)),
                tag,
                payload,
                struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF),
            )
        )

    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)))
        handle.write(chunk(b"IDAT", compressed))
        handle.write(chunk(b"IEND", b""))
