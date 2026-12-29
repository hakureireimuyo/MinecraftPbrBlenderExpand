"""Validated authoring snapshots, in game space. Only Blender handles glTF I/O."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

MAX_BYTES = 8 * 1024 * 1024
FULL = (0, 0, 0, 16, 16, 16)


@dataclass(frozen=True)
class Triangle:
    material: str
    corners: tuple  # Three (x, y, z, u, v) records. UV origin is top left.


@dataclass(frozen=True)
class Node:
    name: str
    pivot: tuple  # Blender object origin, in model space.
    triangles: tuple


@dataclass(frozen=True)
class Box:
    bounds: tuple
    owner: str = ""  # Empty is the definition root.


@dataclass(frozen=True)
class Light:
    name: str
    owner: str
    offset: tuple  # Game axes, relative to the named object origin or root centre.
    rgb: tuple
    intensity: float
    radius: float
    distance: float
    shadows: bool


@dataclass(frozen=True)
class Model:
    # No mesh nodes denotes the exact default cube, with its fixed body origin.
    nodes: tuple = ()
    collision: tuple = ()
    selection: tuple | None = None
    lights: tuple = ()
    cells: tuple = (1, 1, 1)

    @property
    def kind(self):
        return 'MESH' if self.nodes else 'CUBE'


CENTER = (.5, .5, .5)

# Only these texture-less slots resolve to the game's named material sets.
NAMED_SLOTS = {
    'bench': {'timber'}, 'door': {'timber', 'iron'},
    'furnace': {'brick', 'iron', 'soot', 'embers'},
    'stone_slab': {'stone_slab'}, 'torch': {'torch'}, 'glowstone': set(),
}


def cells_for(key):
    return {'door': (1, 2, 1), 'bench': (2, 1, 1)}.get(key, (1, 1, 1))


def placement(key):
    """Mirror registered poses for preview only; GLB contains just the resting pose."""
    if key == 'stone_slab':
        return (0., 8., 0.), 0.
    if key == 'torch':
        return (0., .2432432472705841, -4.45945930480957), .3302973508834839
    return (0., 0., 0.), 0.


def validate_key(key):
    if not re.fullmatch(r"[a-z0-9_-]{1,60}", key) or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9]", key):
        raise ValueError(f"方块 ID {key!r} 无效，请填写小写字母、数字、短横线或下划线，不含放置状态")


def _bounds(values, cells):
    if (len(values) != 6 or any(type(v) is not int for v in values)
            or not all(0 <= values[i] < values[i + 3] <= 16 * cells[i] for i in range(3))):
        raise ValueError(f"方盒必须在声明的占格 {cells} 内且各边非空，收到 {values}")


def _triangle(triangle, cells):
    if not triangle.material.strip() or len(triangle.material.encode()) > 255:
        raise ValueError("UV 网格需要命名的 PBR 材质")
    if len(triangle.corners) != 3:
        raise ValueError("三角形需要三个顶点")
    for v in triangle.corners:
        if (len(v) != 5 or not all(map(math.isfinite, v))
                or not all(0 <= v[i] <= cells[i] for i in range(3))
                or max(abs(v[3]), abs(v[4])) > 4096):
            raise ValueError("网格顶点或 UV 越界")
    a, b, c = triangle.corners
    ab = [x - y for x, y in zip(b, a)]
    ac = [x - y for x, y in zip(c, a)]
    if sum((ab[i] * ac[j] - ab[j] * ac[i]) ** 2 for i, j in ((0, 1), (1, 2), (2, 0))) <= 1e-16:
        raise ValueError("网格含退化三角形，请清理重复顶点")
    if abs(ab[3] * ac[4] - ab[4] * ac[3]) <= 1e-10:
        raise ValueError("三角形 UV 面积为零，请在 Blender 中展开 UV")


def _identifier(name, used):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,63}", name) or name in used:
        raise ValueError(f"程序控制 ID 无效或重复 {name!r}")


def validate(key, model):
    if len(model.cells) != 3 or not all(type(v) is int and 1 <= v <= 15 for v in model.cells):
        raise ValueError(f"{key} 占格每轴必须为 1–15 的整数")
    validate_key(key)
    if model.selection == () and model.collision:
        raise ValueError(f"{key} 没有独立选取框；请添加选取框或勾选“选取沿用碰撞”")
    selection = model.selection or ()
    if max(len(model.nodes), len(model.collision), len(selection)) > 64 or len(model.lights) > 16:
        raise ValueError(f"{key} 最多 64 个网格节点，每类最多 64 个框和 16 盏灯")
    origins = {"": CENTER}
    if not model.nodes:
        if model.cells != (1, 1, 1):
            raise ValueError('默认立方体必须占一格')
        origins['body'] = CENTER
    if sum(len(node.triangles) for node in model.nodes) > 2048:
        raise ValueError(f"{key} 的网格超过 2048 个三角形")
    for node in model.nodes:
        _identifier(node.name, origins)
        if node.name.startswith(('collision', 'selection')):
            raise ValueError(f"{node.name} 使用了交互框保留前缀，请修改网格节点 ID")
        if not node.triangles or len(node.pivot) != 3 or not all(-15 <= v <= 30 for v in node.pivot):
            raise ValueError(f"{key}/{node.name} 网格为空或原点越界")
        for triangle in node.triangles:
            _triangle(triangle, model.cells)
        origins[node.name] = node.pivot
    for obj in (*model.collision, *selection, *model.lights):
        if obj.owner not in origins:
            raise ValueError(f"{key} 引用了不存在的部件 {obj.owner!r}")
    for box in (*model.collision, *selection):
        _bounds(box.bounds, model.cells)
    ids = set()
    for light in model.lights:
        _identifier(light.name, ids)
        ids.add(light.name)
        values = (*light.offset, *light.rgb, light.intensity, light.radius, light.distance)
        if (len(light.offset) != 3 or len(light.rgb) != 3 or not all(map(math.isfinite, values))
                or not all(0 <= a + b <= n for a, b, n in zip(origins[light.owner], light.offset, model.cells))
                or not all(0 <= x <= 1 for x in light.rgb) or not 0 <= light.intensity <= 10000
                or type(light.shadows) is not bool or not 0 <= light.radius <= light.distance or not 0 < light.distance <= 16):
            raise ValueError(f"{key} 点光源越界，请检查相对位置、颜色、功率、半径与范围（最多 16 格）")


def _validate_placement(key, model):
    origins = {'': CENTER, **{node.name: node.pivot for node in model.nodes}}
    if key == 'door' and 'panel' not in origins:
        raise ValueError('门需要名为 panel 的网格节点，请将物体原点放在铰链轴上')
    shift, tilt = placement(key)
    c, s = math.cos(tilt), math.sin(tilt)

    def check(pos):
        if key == 'door':
            px, _, pz = origins['panel']
            x, y, z = pos
            moved = (px + pz - z, y, pz + x - px)
        else:
            x, y, z = (p - .5 for p in pos)
            tilted = (x, y * c - z * s, y * s + z * c)
            moved = (v + .5 + delta / 16 for v, delta in zip(tilted, shift))
        if not all(-1e-6 <= v <= n + 1e-6 for v, n in zip(moved, model.cells)):
            raise ValueError(f'{key} 放置变换后超出占格，请检查节点原点、倾角和偏移')
    from itertools import product
    for node in model.nodes:
        for tri in node.triangles:
            for corner in tri.corners:
                check(corner[:3])
    for box in (*model.collision, *(model.selection or ())):
        for corner in product(*zip(box.bounds[:3], box.bounds[3:])):
            check(tuple(x / 16 for x in corner))
    for light in model.lights:
        check(tuple(a + b for a, b in zip(origins[light.owner], light.offset)))


def material_names(models):
    return {t.material for m in models.values() for node in m.nodes for t in node.triangles}


def validate_game_model(key, model, mode):
    validate(key, model)
    if mode not in ('block', 'cube'):
        raise ValueError(f"{key} 不在可制作名单中，请刷新名单或另存 GLB 草稿")
    expected = cells_for(key)
    if model.cells != expected:
        raise ValueError(f"{key} 的游戏占格需要 {expected}，收到 {model.cells}，请检查占格或另存草稿")
    if mode == 'cube' and model.nodes:
        raise ValueError(f"{key} 的透光渲染要求使用默认立方体")
    if key in ('torch', 'stone_slab', 'furnace', 'door', 'bench') and not model.nodes:
        raise ValueError(f"{key} 需要网格 + UV")
    if key in ('torch', 'stone_slab', 'door'):
        _validate_placement(key, model)
