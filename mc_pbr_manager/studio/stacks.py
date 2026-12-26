"""Contiguous voxel samples. Each exposed quad uses one entire block-face UV."""
from __future__ import annotations

# Offsets are measured across the stage, perpendicular to the viewing direction.
LAYOUTS = (
    ("paving", "地铺", -2.8),
    ("wall", "墙面", 2.65),
    ("stairs", "阶梯", 7.65),
)

BLOCK_SIDES = (
    ((0, -1, 0), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1))),
    ((1, 0, 0), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))),
    ((0, 1, 0), ((1, 1, 0), (0, 1, 0), (0, 1, 1), (1, 1, 1))),
    ((-1, 0, 0), ((0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 1, 1))),
    ((0, 0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))),
    ((0, 0, -1), ((0, 1, 0), (1, 1, 0), (1, 0, 0), (0, 0, 0))),
)


def geometry(layout: str):
    if layout == "paving":
        cells = {(x, y, 0) for x in range(4) for y in range(4)}
    elif layout == "wall":
        cells = {(x, 0, z) for x in range(4) for z in range(3)}
    elif layout == "stairs":
        cells = {(x, y, z) for x in range(3) for y in range(3) for z in range(y + 1)}
    else:
        raise ValueError(layout)

    cx = (1 + max(x for x, y, z in cells)) / 2
    cy = (1 + max(y for x, y, z in cells)) / 2
    indices = {}
    faces = []
    for x, y, z in sorted(cells):
        for (dx, dy, dz), corners in BLOCK_SIDES:
            if (x + dx, y + dy, z + dz) in cells:
                continue  # No coincident interior surfaces, even for transparent materials.
            face = []
            for vx, vy, vz in corners:
                vertex = (x + vx - cx, y + vy - cy, z + vz)
                face.append(indices.setdefault(vertex, len(indices)))
            faces.append(face)
    return list(indices), faces
