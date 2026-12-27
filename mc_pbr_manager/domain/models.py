"""MCMD v2. Pure Python so authoring tools can check a library without Blender."""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
from tempfile import NamedTemporaryFile
from contextlib import closing

VERSION = 2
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
    shift: tuple = (0., 0., 0.)  # Alternative placement, in sixteenths after rotation.
    tilt: float = 0.  # Radians around game X through the first cell centre.

    @property
    def kind(self):
        return 'MESH' if self.nodes else 'CUBE'


CENTER = (.5, .5, .5)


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
    if not re.fullmatch(r"[a-z0-9_]{1,255}", key):
        raise ValueError(f"请填写方块 ID，朝向和亮灭由程序控制 {key!r}")
    selection = model.selection or ()
    if max(len(model.nodes), len(model.collision), len(selection)) > 64 or len(model.lights) > 16:
        raise ValueError(f"{key} 最多 64 个网格节点，每类最多 64 个框和 16 盏灯")
    if (len(model.shift) != 3 or not all(-16 <= v <= 16 for v in model.shift)
            or not -math.pi / 2 - 1e-6 <= model.tilt <= math.pi / 2 + 1e-6):
        raise ValueError(f"{key} 放置变换越界")
    origins = {"": CENTER}
    if not model.nodes:
        if model.cells != (1, 1, 1) or any(model.shift) or model.tilt:
            raise ValueError('默认立方体必须占一格且不带放置偏移')
        origins['body'] = CENTER
    if sum(len(node.triangles) for node in model.nodes) > 2048:
        raise ValueError(f"{key} 的网格超过 2048 个三角形")
    for node in model.nodes:
        _identifier(node.name, origins)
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


def encode(models):
    if not 1 <= len(models) <= 4096:
        raise ValueError("模型库需要 1–4096 个定义")
    out = bytearray(struct.pack("<4sHHH", b"MCMD", VERSION, 0, len(models)))

    def string(text):
        data = text.encode("utf-8")
        if len(data) > 255:
            raise ValueError("名称超过 255 字节")
        out.append(len(data))
        out.extend(data)

    for key, model in sorted(models.items()):
        validate(key, model)
        string(key)
        out.extend(model.cells)
        out.extend((len(model.nodes), len(model.collision),
                    255 if model.selection is None else len(model.selection), len(model.lights)))
        if model.nodes:
            out.extend(struct.pack('<4f', *model.shift, model.tilt))
        for node in model.nodes:
            string(node.name)
            out.extend(struct.pack('<3fH', *node.pivot, len(node.triangles)))
            for tri in node.triangles:
                string(tri.material)
                for v in tri.corners:
                    out.extend(struct.pack("<5f", *v))
        for box in (*model.collision, *(model.selection or ())):
            string(box.owner)
            out.extend(box.bounds)
        for light in model.lights:
            string(light.name)
            string(light.owner)
            out.extend(struct.pack("<9fB", *light.offset, *light.rgb, light.intensity,
                                   light.radius, light.distance, light.shadows))
    if len(out) > MAX_BYTES:
        raise ValueError("模型库超过 8 MiB")
    return bytes(out)


def decode(data):
    if len(data) > MAX_BYTES:
        raise ValueError("模型库超过 8 MiB")
    pos = 0

    def take(n):
        nonlocal pos
        if pos + n > len(data):
            raise ValueError("模型文件被截断")
        pos += n
        return data[pos - n:pos]

    def string():
        return take(take(1)[0]).decode("utf-8")

    def flag():
        value = take(1)[0]
        if value > 1:
            raise ValueError("未知的模型标志位")
        return bool(value)

    magic, version, flags, count = struct.unpack("<4sHHH", take(10))
    if (magic, version, flags) != (b"MCMD", VERSION, 0) or not 1 <= count <= 4096:
        raise ValueError("需要 MCMD v2 模型库，请用新版插件重新导出模型定义")
    result = {}
    for _ in range(count):
        key = string()
        if key in result:
            raise ValueError(f"重复的定义 {key}")
        cells = tuple(take(3))
        np, nc, ns, nl = take(4)
        if np > 64 or nc > 64 or (ns != 255 and ns > 64) or nl > 16:
            raise ValueError("模型部件、框或光源数量越界")
        nodes = []
        placement = struct.unpack('<4f', take(16)) if np else (0.,) * 4
        remaining = 2048
        for _ in range(np):
            name = string()
            *pivot, count_tri = struct.unpack('<3fH', take(14))
            if not 1 <= count_tri <= remaining:
                raise ValueError("三角形数量越界")
            remaining -= count_tri
            triangles = tuple(Triangle(string(), tuple(struct.unpack("<5f", take(20))
                                                       for _ in range(3))) for _ in range(count_tri))
            nodes.append(Node(name, tuple(pivot), triangles))
        boxes = []
        for _ in range(nc + (0 if ns == 255 else ns)):
            owner = string()
            boxes.append(Box(tuple(take(6)), owner))
        lights = []
        for _ in range(nl):
            name, owner = string(), string()
            values = struct.unpack("<9f", take(36))
            lights.append(Light(name, owner, values[:3], values[3:6], *values[6:], flag()))
        model = Model(tuple(nodes), tuple(boxes[:nc]), None if ns == 255 else tuple(boxes[nc:]), tuple(lights),
                      cells, placement[:3], placement[3])
        validate(key, model)
        result[key] = model
    if pos != len(data):
        raise ValueError("模型文件末尾存在多余数据")
    return result


def read(path):
    with Path(path).open("rb") as stream:
        return decode(stream.read(MAX_BYTES + 1))


def roster(db_path):
    """The game owns this table. Never create or modify it from Blender."""
    with closing(sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)) as conn:
        try:
            result = {}
            for block, mode in conn.execute("SELECT DISTINCT block_id, mode FROM model_roster ORDER BY block_id"):
                if mode not in ('block', 'cube', 'procedural') or block in result:
                    raise ValueError('模型名单过期或有冲突，请重新运行 minecraft roster')
                result[block] = mode
            return result
        except sqlite3.OperationalError as exc:
            raise ValueError("缺少模型名单，请用新版 minecraft roster 更新游戏库") from exc


def _validate_placement(key, model):
    origins = {'': CENTER, **{node.name: node.pivot for node in model.nodes}}
    if key == 'door' and 'panel' not in origins:
        raise ValueError('门需要名为 panel 的网格节点，请将物体原点放在铰链轴上')
    c, s = math.cos(model.tilt), math.sin(model.tilt)

    def check(pos):
        if key == 'door':
            px, _, pz = origins['panel']
            x, y, z = pos
            moved = (px + pz - z, y, pz + x - px)
        else:
            x, y, z = (p - .5 for p in pos)
            tilted = (x, y * c - z * s, y * s + z * c)
            moved = (v + .5 + delta / 16 for v, delta in zip(tilted, model.shift))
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
    expected = {'door': (1, 2, 1), 'bench': (2, 1, 1)}.get(key, (1, 1, 1))
    if model.cells != expected:
        raise ValueError(f"{key} 的游戏占格需要 {expected}，收到 {model.cells}，请检查占格或另存草稿")
    if mode == 'cube' and model.nodes:
        raise ValueError(f"{key} 的透光渲染要求使用默认立方体")
    if key not in ('torch', 'stone_slab') and (any(model.shift) or model.tilt):
        raise ValueError(f"{key} 没有注册第二种放置方式")
    if key in ('torch', 'stone_slab', 'furnace', 'door', 'bench') and not model.nodes:
        raise ValueError(f"{key} 需要网格 + UV")
    if key in ('torch', 'stone_slab', 'door'):
        _validate_placement(key, model)


def publish(path, changes, states, *, publish_materials=None):
    """Merge only explicit definitions, validate the whole library, then atomically replace."""
    path = Path(path)
    if not changes:
        raise ValueError("没有可发布的模型定义")
    models = read(path) if path.exists() else {}
    models.update(changes)
    required = {k for k, mode in states.items() if mode in ("block", "cube")}
    if set(models) != required:
        unknown = sorted(set(models) - required)
        missing = sorted(required - set(models))
        raise ValueError(f"模型与名单不匹配。未注册 {unknown[:3]}，缺少 {missing[:3]}。请先指定游戏自带的完整模型库")
    for key, model in models.items():
        validate_game_model(key, model, states[key])
    if len(material_names(models)) > 128:
        raise ValueError("全库最多 128 套网格专用材质")
    write(path, models, before_replace=publish_materials)
    return len(changes)


def write(path, models, *, before_replace=None):
    path = Path(path)
    data = encode(models)
    decode(data)  # Check the actual f32 representation before replacing a working asset.
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        if before_replace:
            before_replace()
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
