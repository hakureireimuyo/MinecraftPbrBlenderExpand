"""MCMD v1. Pure Python so authoring tools can check a library without Blender."""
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

VERSION = 1
MAX_BYTES = 8 * 1024 * 1024
FULL = (0, 0, 0, 16, 16, 16)


@dataclass(frozen=True)
class Triangle:
    material: str
    corners: tuple  # Three (x, y, z, u, v) records. UV origin is top left.


@dataclass(frozen=True)
class Part:
    name: str
    material: str
    bounds: tuple
    emissive: bool = False
    triangles: tuple = ()


@dataclass(frozen=True)
class Box:
    bounds: tuple
    owner: str = ""  # Empty is the definition root.


@dataclass(frozen=True)
class Light:
    owner: str
    offset: tuple  # Game axes, relative to the part centre or cell minimum.
    rgb: tuple
    intensity: float
    radius: float
    distance: float
    shadows: bool


@dataclass(frozen=True)
class Model:
    parts: tuple
    collision: tuple = ()
    selection: tuple | None = None  # None follows collision. An empty tuple disables targeting.
    lights: tuple = ()
    cells: tuple = (1, 1, 1)  # Explicit occupied volume in game XYZ. Never derived from boxes.


def center(bounds):
    return tuple((bounds[i] + bounds[i + 3]) / 32 for i in range(3))


def _bounds(values, cells):
    if (len(values) != 6 or any(type(v) is not int for v in values)
            or not all(0 <= values[i] < values[i + 3] <= 16 * cells[i] for i in range(3))):
        raise ValueError(f"方盒必须在声明的占格 {cells} 内且各边非空，收到 {values}")


def _triangle(triangle, bounds):
    if not triangle.material.strip() or len(triangle.material.encode()) > 255:
        raise ValueError("UV 网格需要命名的 PBR 材质")
    if len(triangle.corners) != 3:
        raise ValueError("三角形需要三个顶点")
    for v in triangle.corners:
        if (len(v) != 5 or not all(map(math.isfinite, v))
                or not all(bounds[i] <= v[i] * 16 <= bounds[i + 3] for i in range(3))
                or max(abs(v[3]), abs(v[4])) > 4096):
            raise ValueError("网格顶点或 UV 越界")
    a, b, c = triangle.corners
    ab = [x - y for x, y in zip(b, a)]
    ac = [x - y for x, y in zip(c, a)]
    if sum((ab[i] * ac[j] - ab[j] * ac[i]) ** 2 for i, j in ((0, 1), (1, 2), (2, 0))) <= 1e-16:
        raise ValueError("网格含退化三角形，请清理重复顶点")
    if abs(ab[3] * ac[4] - ab[4] * ac[3]) <= 1e-10:
        raise ValueError("三角形 UV 面积为零，请在 Blender 中展开 UV")


def validate(key, model):
    if len(model.cells) != 3 or not all(type(v) is int and 1 <= v <= 15 for v in model.cells):
        raise ValueError(f"{key} 占格每轴必须为 1–15 的整数")
    if not re.fullmatch(r"[a-z0-9_]+(?:\[[a-z0-9_=,]+\])?", key):
        raise ValueError(f"无效的状态名 {key!r}")
    selection = model.selection or ()
    if not 1 <= len(model.parts) <= 64 or max(len(model.collision), len(selection)) > 64 or len(model.lights) > 16:
        raise ValueError(f"{key} 需要 1–64 个部件，每类最多 64 个框和 16 盏灯")
    origins = {"": (0., 0., 0.)}
    if sum(len(part.triangles) for part in model.parts) > 2048:
        raise ValueError(f"{key} 的静态网格超过 2048 个三角形")
    for part in model.parts:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,63}", part.name) or part.name in origins:
            raise ValueError(f"{key} 部件 ID 无效或重复 {part.name!r}")
        if not re.fullmatch(r"[a-z0-9_]+", part.material):
            raise ValueError(f"{key}/{part.name} 缺少合法的材质槽")
        _bounds(part.bounds, model.cells)
        for triangle in part.triangles:
            _triangle(triangle, part.bounds)
        origins[part.name] = center(part.bounds)
    for obj in (*model.collision, *selection, *model.lights):
        if obj.owner not in origins:
            raise ValueError(f"{key} 引用了不存在的部件 {obj.owner!r}")
    for box in (*model.collision, *selection):
        _bounds(box.bounds, model.cells)
    for light in model.lights:
        values = (*light.offset, *light.rgb, light.intensity, light.radius, light.distance)
        if (len(light.offset) != 3 or len(light.rgb) != 3 or not all(map(math.isfinite, values))
                or not all(0 <= a + b <= n for a, b, n in zip(origins[light.owner], light.offset, model.cells))
                or not all(0 <= x <= 1 for x in light.rgb) or not 0 <= light.intensity <= 10000
                or not 0 <= light.radius <= light.distance or not 0 < light.distance <= 16):
            raise ValueError(f"{key} 点光源越界，请检查相对位置、颜色、功率、半径与范围（最多 16 格）")


def encode(models):
    if not 1 <= len(models) <= 4096:
        raise ValueError("模型库需要 1–4096 个状态")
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
        out.extend((len(model.parts), len(model.collision),
                    255 if model.selection is None else len(model.selection), len(model.lights)))
        for part in model.parts:
            string(part.name)
            string(part.material)
            out.extend(part.bounds)
            out.append(int(part.emissive) | (2 if part.triangles else 0))
            if part.triangles:
                out.extend(struct.pack("<H", len(part.triangles)))
                for tri in part.triangles:
                    string(tri.material)
                    for v in tri.corners:
                        out.extend(struct.pack("<5f", *v))
        for box in (*model.collision, *(model.selection or ())):
            string(box.owner)
            out.extend(box.bounds)
        for light in model.lights:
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
        raise ValueError("需要 MCMD v1 模型库，请检查版本、标志和状态数")
    result = {}
    for _ in range(count):
        key = string()
        if key in result:
            raise ValueError(f"重复的状态 {key}")
        cells = tuple(take(3))
        np, nc, ns, nl = take(4)
        if not 1 <= np <= 64 or nc > 64 or (ns != 255 and ns > 64) or nl > 16:
            raise ValueError("模型部件、框或光源数量越界")
        parts = []
        remaining = 2048
        for _ in range(np):
            name, slot, bounds, flags = string(), string(), tuple(take(6)), take(1)[0]
            if flags & ~3:
                raise ValueError("未知的部件标志位")
            triangles = ()
            if flags & 2:
                count_tri = struct.unpack("<H", take(2))[0]
                if not 1 <= count_tri <= remaining:
                    raise ValueError("三角形数量越界")
                remaining -= count_tri
                triangles = tuple(Triangle(string(), tuple(struct.unpack("<5f", take(20))
                                                           for _ in range(3))) for _ in range(count_tri))
            parts.append(Part(name, slot, bounds, bool(flags & 1), triangles))
        boxes = []
        for _ in range(nc + (0 if ns == 255 else ns)):
            owner = string()
            boxes.append(Box(tuple(take(6)), owner))
        lights = []
        for _ in range(nl):
            owner = string()
            values = struct.unpack("<9f", take(36))
            lights.append(Light(owner, values[:3], values[3:6], *values[6:], flag()))
        model = Model(tuple(parts), tuple(boxes[:nc]), None if ns == 255 else tuple(boxes[nc:]), tuple(lights), cells)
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
            return {key: (block, mode) for key, block, mode in conn.execute(
                "SELECT state_key, block_id, mode FROM model_roster ORDER BY state_key"
            )}
        except sqlite3.OperationalError as exc:
            raise ValueError("缺少模型名单，请用新版 minecraft roster 更新游戏库") from exc


def material_names(models):
    return {t.material for m in models.values() for p in m.parts for t in p.triangles}


def publish(path, changes, states, *, publish_materials=None):
    """Merge only explicit definitions, validate the whole library, then atomically replace."""
    path = Path(path)
    if not changes:
        raise ValueError("没有可发布的模型定义")
    models = read(path) if path.exists() else {}
    models.update(changes)
    required = {k for k, (_, mode) in states.items() if mode in ("parts", "cube")}
    if set(models) != required:
        unknown = sorted(set(models) - required)
        missing = sorted(required - set(models))
        raise ValueError(f"模型与名单不匹配。未注册 {unknown[:3]}，缺少 {missing[:3]}。请先指定游戏自带的完整模型库")
    materials = {block for block, mode in states.values() if mode == "parts"}
    for key, model in models.items():
        block, mode = states[key]
        if model.cells != (1, 1, 1):
            raise ValueError(f"{key} 当前游戏只注册了单格状态，多格草稿请单独导出")
        if mode == "cube":
            if len(model.parts) != 1 or model.parts[0] != Part(model.parts[0].name, block, FULL):
                raise ValueError(f"{key} 的透光渲染要求使用自身材质的完整方块")
        elif any(part.material not in materials for part in model.parts):
            raise ValueError(f"{key} 含未知或不支持的部件材质，请从不透明方块名单选择")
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
