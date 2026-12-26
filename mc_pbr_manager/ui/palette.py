"""4-bit grayscale fixed palette, used-color swatch history, and custom color chip icons."""
from __future__ import annotations

import colorsys
import traceback

import bpy
import bpy.utils.previews
import numpy as np

from ..domain.records import active_channel_key, active_set, library_db_abs
from ..storage import db
from ..storage.images import read_pixels

MAX_USED_COLORS = 64
ICON_SIZE = 16

# 16 discrete 4-bit grayscale levels (0x0..0xF -> 0, 17, 34, ..., 255).
GRAY_4BIT_STEPS: tuple[tuple[int, int, str], ...] = tuple(
    (step, step * 17, f"#{step * 17:02X}{step * 17:02X}{step * 17:02X}")
    for step in range(16)
)

CHANNEL_NEUTRALS: dict[str, tuple[int, int, int, str]] = {
    "albedo": (128, 128, 128, "中性 128"),
    "opacity": (255, 255, 255, "不透明 255"),
    "normal": (128, 128, 255, "平坦法线"),
    "height": (128, 128, 128, "零位 128"),
    "ao": (255, 255, 255, "无遮蔽 255"),
    "roughness": (128, 128, 128, "中性 128"),
    "metallic": (0, 0, 0, "非金属 0"),
    "f0": (10, 10, 10, "电介质 10"),
    "emissive": (0, 0, 0, "无发光 0"),
}

_PCOLL = None
# image.session_uid -> (fingerprint, set_of_rgb_u8_tuples)
_CANVAS_TRACKER: dict[int, tuple[tuple[tuple[int, ...], int], set[tuple[int, int, int]]]] = {}


def srgb_to_linear(c: float) -> float:
    if c <= 0.0:
        return 0.0
    if c <= 0.04045:
        return c / 12.92
    if c >= 1.0:
        return 1.0
    return ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    if c <= 0.0:
        return 0.0
    if c <= 0.0031308:
        return c * 12.92
    if c >= 1.0:
        return 1.0
    return 1.055 * (c ** (1.0 / 2.4)) - 0.055


def rgb_u8_to_hex(r: int, g: int, b: int) -> str:
    r = max(0, min(255, int(r)))
    g = max(0, min(255, int(g)))
    b = max(0, min(255, int(b)))
    return f"#{r:02X}{g:02X}{b:02X}"


def normalize_hex(text: str) -> str | None:
    token = (text or "").strip().upper()
    if token.startswith("#"):
        token = token[1:]
    if len(token) == 6 and all(ch in "0123456789ABCDEF" for ch in token):
        return f"#{token}"
    return None


def hex_to_rgb_u8(hex_code: str) -> tuple[int, int, int]:
    norm = normalize_hex(hex_code)
    if not norm:
        return (128, 128, 128)
    return (int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16))


def _pack_rgba_i32(r: int, g: int, b: int, a: int) -> int:
    u = ((a & 0xFF) << 24) | ((b & 0xFF) << 16) | ((g & 0xFF) << 8) | (r & 0xFF)
    return u - 0x100000000 if u >= 0x80000000 else u


def _build_swatch_icon(key: str, r: int, g: int, b: int) -> int:
    global _PCOLL
    if _PCOLL is None:
        return 0
    existing = _PCOLL.get(key)
    if existing is not None:
        return existing.icon_id

    lum = 0.299 * r + 0.587 * g + 0.114 * b
    border_v = 120 if lum < 88 else 26
    transparent = _pack_rgba_i32(0, 0, 0, 0)
    border = _pack_rgba_i32(border_v, border_v, border_v, 230)
    fill = _pack_rgba_i32(r, g, b, 255)

    n = ICON_SIZE
    pixels_i32: list[int] = []
    for y in range(n):
        for x in range(n):
            if (x in (0, n - 1)) and (y in (0, n - 1)):
                pixels_i32.append(transparent)
            elif x in (0, n - 1) or y in (0, n - 1):
                pixels_i32.append(border)
            else:
                pixels_i32.append(fill)

    try:
        icon = _PCOLL.new(key)
        icon.is_icon_custom = True
        icon.icon_size = (n, n)
        if len(icon.icon_pixels) == n * n:
            icon.icon_pixels = pixels_i32
        else:
            rf = srgb_to_linear(r / 255.0)
            gf = srgb_to_linear(g / 255.0)
            bf = srgb_to_linear(b / 255.0)
            bf_v = srgb_to_linear(border_v / 255.0)
            floats: list[float] = []
            for y in range(n):
                for x in range(n):
                    if (x in (0, n - 1)) and (y in (0, n - 1)):
                        floats.extend((0.0, 0.0, 0.0, 0.0))
                    elif x in (0, n - 1) or y in (0, n - 1):
                        floats.extend((bf_v, bf_v, bf_v, 0.9))
                    else:
                        floats.extend((rf, gf, bf, 1.0))
            icon.icon_pixels_float = floats
        return icon.icon_id
    except Exception:
        return 0


def icon_id_for_rgb(r: int, g: int, b: int) -> int:
    hex_key = rgb_u8_to_hex(r, g, b)
    return _build_swatch_icon(f"c_{hex_key[1:]}", r, g, b)


def icon_id_for_hex(hex_code: str) -> int:
    norm = normalize_hex(hex_code)
    if not norm:
        return 0
    r, g, b = hex_to_rgb_u8(norm)
    return _build_swatch_icon(f"c_{norm[1:]}", r, g, b)


def paint_color_targets(context=None, scene=None):
    ts = getattr(context, "tool_settings", None) if context is not None else None
    if ts is None:
        scn = scene or (getattr(context, "scene", None) if context is not None else None)
        if scn is None:
            scn = getattr(bpy.context, "scene", None)
        ts = getattr(scn, "tool_settings", None) if scn is not None else None
    if ts is None:
        return None, None
    ip = getattr(ts, "image_paint", None)
    ups = getattr(ip, "unified_paint_settings", None) if ip is not None else None
    if ups is None:
        ups = getattr(ts, "unified_paint_settings", None)
    brush = getattr(ip, "brush", None) if ip is not None else None
    return ups, brush


def active_paint_color_owner(context=None, scene=None):
    ups, brush = paint_color_targets(context, scene)
    if ups is not None and (getattr(ups, "use_unified_color", False) or brush is None):
        return ups
    return brush or ups


def _color_prop_meta(target) -> tuple[str, int]:
    try:
        prop = target.bl_rna.properties.get("color")
        if prop is not None:
            return getattr(prop, "subtype", "COLOR_GAMMA"), int(
                getattr(prop, "array_length", 3) or 3
            )
    except Exception:
        pass
    return "COLOR_GAMMA", 3


def _encode_target_color(target, r_u8: int, g_u8: int, b_u8: int, *, non_color: bool):
    subtype, length = _color_prop_meta(target)
    rf, gf, bf = r_u8 / 255.0, g_u8 / 255.0, b_u8 / 255.0
    if not non_color and subtype == "COLOR":
        rf, gf, bf = srgb_to_linear(rf), srgb_to_linear(gf), srgb_to_linear(bf)
    return (rf, gf, bf, 1.0) if length == 4 else (rf, gf, bf)


def get_brush_rgb_u8(
    context=None, scene=None, *, non_color: bool = False
) -> tuple[int, int, int] | None:
    owner = active_paint_color_owner(context, scene)
    if owner is None or not hasattr(owner, "color"):
        return None
    try:
        raw = tuple(owner.color)[:3]
    except Exception:
        return None
    subtype, _ = _color_prop_meta(owner)
    vals = []
    for c in raw:
        v = float(c)
        if not non_color and subtype == "COLOR":
            v = linear_to_srgb(v)
        vals.append(max(0, min(255, int(round(v * 255.0)))))
    return (vals[0], vals[1], vals[2])


def set_brush_rgb_u8(
    context, r_u8: int, g_u8: int, b_u8: int, *, non_color: bool = False
) -> bool:
    ups, brush = paint_color_targets(context)
    applied = False
    ups_ok = False
    if ups is not None and hasattr(ups, "color"):
        try:
            ups.color = _encode_target_color(ups, r_u8, g_u8, b_u8, non_color=non_color)
            applied = True
            ups_ok = True
        except Exception:
            pass

    brush_ok = False
    if brush is not None and hasattr(brush, "color"):
        readonly = getattr(brush, "library", None) is not None
        if not readonly:
            try:
                readonly = bool(brush.is_property_readonly("color"))
            except Exception:
                readonly = False
        if not readonly:
            try:
                brush.color = _encode_target_color(
                    brush, r_u8, g_u8, b_u8, non_color=non_color
                )
                applied = True
                brush_ok = True
            except Exception:
                pass

    if (
        not brush_ok
        and ups_ok
        and hasattr(ups, "use_unified_color")
        and not ups.use_unified_color
    ):
        try:
            ups.use_unified_color = True
        except Exception:
            pass

    tag_paint_areas_redraw(context)
    return applied


def tag_paint_areas_redraw(context=None) -> None:
    wm = getattr(context, "window_manager", None) or getattr(
        bpy.context, "window_manager", None
    )
    if wm is None:
        return
    for win in wm.windows:
        screen = win.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type in {"VIEW_3D", "IMAGE_EDITOR", "PROPERTIES"}:
                area.tag_redraw()


def scene_used_hex_list(scene) -> list[str]:
    if scene is None or not hasattr(scene, "mc_pbr_used_colors"):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in scene.mc_pbr_used_colors:
        norm = normalize_hex(item.hex_color)
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def sync_used_color_icons(scene) -> None:
    for code in scene_used_hex_list(scene):
        icon_id_for_hex(code)


def set_scene_used_hex_list(
    scene, colors: list[str], *, persist: bool = False
) -> None:
    if scene is None or not hasattr(scene, "mc_pbr_used_colors"):
        return
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in colors:
        norm = normalize_hex(raw)
        if norm and norm not in seen:
            seen.add(norm)
            cleaned.append(norm)
    if len(cleaned) > MAX_USED_COLORS:
        cleaned = cleaned[-MAX_USED_COLORS:]

    scene.mc_pbr_used_colors.clear()
    for code in cleaned:
        entry = scene.mc_pbr_used_colors.add()
        entry.hex_color = code
        icon_id_for_hex(code)

    if persist:
        try:
            db.save_used_colors(library_db_abs(scene), cleaned)
        except Exception:
            traceback.print_exc()


def load_used_colors_from_db(scene) -> None:
    if scene is None:
        return
    stored = db.load_used_colors(library_db_abs(scene))
    if stored is not None:
        set_scene_used_hex_list(scene, stored, persist=False)
    else:
        sync_used_color_icons(scene)


def add_used_rgb(scene, r: int, g: int, b: int, *, persist: bool = True) -> bool:
    if scene is None or not hasattr(scene, "mc_pbr_used_colors"):
        return False
    code = rgb_u8_to_hex(r, g, b)
    current = scene_used_hex_list(scene)
    if code in current:
        icon_id_for_hex(code)
        return False
    current.append(code)
    if len(current) > MAX_USED_COLORS:
        current = current[-MAX_USED_COLORS:]
    set_scene_used_hex_list(scene, current, persist=persist)
    return True


def remove_used_hex(scene, hex_code: str, *, persist: bool = True) -> bool:
    norm = normalize_hex(hex_code)
    if not norm or scene is None:
        return False
    current = scene_used_hex_list(scene)
    if norm not in current:
        return False
    current = [c for c in current if c != norm]
    set_scene_used_hex_list(scene, current, persist=persist)
    return True


def clear_used_colors(scene, *, persist: bool = True) -> None:
    set_scene_used_hex_list(scene, [], persist=persist)


def _visible_rgb_u8(image) -> tuple[tuple[tuple[int, ...], int], np.ndarray] | None:
    rgba = read_pixels(image)
    if rgba is None or rgba.size == 0:
        return None
    u8 = np.rint(np.clip(rgba, 0.0, 1.0) * 255.0).astype(np.uint8)
    fp = (u8.shape, hash(u8.tobytes()))
    visible = u8[..., :3][u8[..., 3] >= 13]
    return fp, visible


def reset_canvas_tracker() -> None:
    _CANVAS_TRACKER.clear()


def prime_canvas_baseline(image) -> None:
    """Snapshot an image's current colors so programmatic loads/resets don't spam history."""
    if image is None:
        return
    snap = _visible_rgb_u8(image)
    if snap is None:
        return
    fp, visible = snap
    if visible.size == 0:
        _CANVAS_TRACKER[image.session_uid] = (fp, set())
        return
    uniq = np.unique(visible.reshape(-1, 3), axis=0)
    _CANVAS_TRACKER[image.session_uid] = (
        fp,
        {(int(r), int(g), int(b)) for r, g, b in uniq},
    )


def extract_colors_from_active_set(scene, limit: int = 32) -> int:
    item = active_set(scene)
    if item is None or item.albedo is None:
        return 0
    snap = _visible_rgb_u8(item.albedo)
    if snap is None:
        return 0
    fp, visible = snap
    if visible.size == 0:
        return 0
    flat = visible.reshape(-1, 3)
    uniq, counts = np.unique(flat, axis=0, return_counts=True)
    pairs = [
        ((int(rgb[0]), int(rgb[1]), int(rgb[2])), int(cnt))
        for rgb, cnt in zip(uniq, counts)
    ]
    if len(pairs) > 1:
        pairs = [p for p in pairs if p[0] != (128, 128, 128)] or pairs
    pairs.sort(key=lambda p: -p[1])
    chosen = [rgb for rgb, _ in pairs[:limit]]
    chosen.sort(
        key=lambda rgb: colorsys.rgb_to_hsv(
            rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
        )
    )

    current = scene_used_hex_list(scene)
    seen = set(current)
    added = 0
    for r, g, b in chosen:
        code = rgb_u8_to_hex(r, g, b)
        if code not in seen:
            seen.add(code)
            current.append(code)
            added += 1
    if added > 0:
        if len(current) > MAX_USED_COLORS:
            current = current[-MAX_USED_COLORS:]
        set_scene_used_hex_list(scene, current, persist=True)
    _CANVAS_TRACKER[item.albedo.session_uid] = (
        fp,
        {(int(rgb[0]), int(rgb[1]), int(rgb[2])) for rgb in uniq},
    )
    return added


def _scan_active_canvas(scene) -> None:
    if scene is None or active_channel_key(scene) != "albedo":
        return
    item = active_set(scene)
    if item is None or item.albedo is None:
        return
    img = item.albedo
    uid = img.session_uid
    snap = _visible_rgb_u8(img)
    if snap is None:
        return
    fp, visible = snap
    prev = _CANVAS_TRACKER.get(uid)
    if prev is not None and prev[0] == fp:
        return

    if visible.size == 0:
        current_set: set[tuple[int, int, int]] = set()
    else:
        uniq = np.unique(visible.reshape(-1, 3), axis=0)
        current_set = {(int(r), int(g), int(b)) for r, g, b in uniq}

    if prev is None:
        _CANVAS_TRACKER[uid] = (fp, current_set)
        return

    added_colors = sorted(current_set - prev[1])
    _CANVAS_TRACKER[uid] = (fp, current_set)

    if 1 <= len(added_colors) <= 8:
        current_hex = scene_used_hex_list(scene)
        seen = set(current_hex)
        changed = False
        for r, g, b in added_colors:
            code = rgb_u8_to_hex(r, g, b)
            if code not in seen:
                seen.add(code)
                current_hex.append(code)
                changed = True
        if changed:
            if len(current_hex) > MAX_USED_COLORS:
                current_hex = current_hex[-MAX_USED_COLORS:]
            set_scene_used_hex_list(scene, current_hex, persist=True)
            tag_paint_areas_redraw()


def _has_running_modal_operators(wm) -> bool:
    for win in wm.windows:
        if len(getattr(win, "modal_operators", ())) > 0:
            return True
    return False


def _tick():
    try:
        wm = getattr(bpy.context, "window_manager", None)
        if wm is not None and not _has_running_modal_operators(wm):
            from ..domain import texture_sets

            scenes = []
            for win in wm.windows:
                if win.scene is not None and not any(win.scene == s for s in scenes):
                    scenes.append(win.scene)
            for scene in scenes:
                _scan_active_canvas(scene)
                texture_sets.flush_dirty_sets(scene)
    except Exception:
        traceback.print_exc()
    return 0.4


def register():
    global _PCOLL
    if _PCOLL is None:
        _PCOLL = bpy.utils.previews.new()
    for _step, byte_val, _hex in GRAY_4BIT_STEPS:
        icon_id_for_rgb(byte_val, byte_val, byte_val)
    for r, g, b, _label in CHANNEL_NEUTRALS.values():
        icon_id_for_rgb(r, g, b)
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.4, persistent=True)


def unregister():
    global _PCOLL
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _CANVAS_TRACKER.clear()
    if _PCOLL is not None:
        bpy.utils.previews.remove(_PCOLL)
        _PCOLL = None
