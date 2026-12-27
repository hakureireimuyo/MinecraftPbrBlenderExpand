"""Standalone 'MC PBR 工作台' Editor Type rendered as a native Properties-style settings panel.

`MC PBR 工作台` and Blender's native `属性 (Properties)` editor behave as completely
independent entries in the top-left Editor Type dropdown menu:
- Choosing `MC PBR 工作台` in any editor's top-left selector switches to the MC PBR settings UI.
- Choosing `属性` (or any other editor) from `MC PBR 工作台`'s top-left selector switches cleanly
  to vanilla Blender Properties (or that target editor), with no "return" button required.
"""
from __future__ import annotations

import traceback

import bpy
from bpy.props import EnumProperty

from .. import core
from . import panels

WORKBENCH_TREE_TYPE = "MCPBR_NodeTree"
LEGACY_TREE_NAME = ".MC_PBR_Workbench"
PIN_WORLD_NAME = ".MC_PBR_Workbench_Pin"
PIN_TAG = "mc_pbr_workbench_pin"

_ORIG_PROP_HEADER_DRAW = None
_ORIG_PROP_NAV_DRAW = None
_ORIG_NODE_HEADER_DRAW = None
_WRAPPED_PANEL_CLASSES: list[type] = []
_LAST_SUBCLASS_COUNT = -1
_SWITCHER_GUARD = False
# Keep EnumProperty dynamic item tuples alive in Python memory to prevent Blender RNA string GC bugs.
_EDITOR_ITEMS_CACHE: list[tuple] = []


class MCPBR_NT_workbench(bpy.types.NodeTree):
    """Registers 'MC PBR 工作台' in Blender's native top-left Editor Type dropdown menu."""

    bl_idname = WORKBENCH_TREE_TYPE
    bl_label = "MC PBR 工作台"
    bl_description = "Minecraft PBR 材质绘制、调色盘与方块配对独立设置面板"
    bl_icon = "MATERIAL"


def is_workbench_space(space) -> bool:
    if space is None or getattr(space, "type", "") != "PROPERTIES":
        return False
    if not getattr(space, "use_pin_id", False):
        return False
    pin = getattr(space, "pin_id", None)
    if pin is None:
        return False
    try:
        return bool(pin.get(PIN_TAG)) or getattr(pin, "name", "") == PIN_WORLD_NAME
    except Exception:
        return getattr(pin, "name", "") == PIN_WORLD_NAME


def ensure_pin_world():
    world = bpy.data.worlds.get(PIN_WORLD_NAME)
    if world is None:
        world = bpy.data.worlds.new(PIN_WORLD_NAME)
    try:
        world[PIN_TAG] = True
    except Exception:
        pass
    try:
        world.use_fake_user = True
    except Exception:
        pass
    return world


def _unpin_workbench_space(sbuts) -> None:
    if sbuts is None or getattr(sbuts, "type", "") != "PROPERTIES":
        return
    try:
        sbuts.use_pin_id = False
        sbuts.pin_id = None
    except Exception:
        pass
    if hasattr(sbuts, "outliner_sync"):
        try:
            sbuts.outliner_sync = "AUTO"
        except Exception:
            pass
    try:
        if getattr(sbuts, "context", "") == "WORLD":
            sbuts.context = "OBJECT"
    except Exception:
        pass


def _remove_legacy_node_groups() -> None:
    node_groups = getattr(bpy.data, "node_groups", None)
    if node_groups is None:
        return
    for ng in list(node_groups):
        if (
            getattr(ng, "bl_idname", "") == WORKBENCH_TREE_TYPE
            or getattr(ng, "name", "") == LEGACY_TREE_NAME
        ):
            try:
                node_groups.remove(ng)
            except Exception:
                pass


def configure_properties_space_as_workbench(sbuts) -> None:
    if sbuts is None or getattr(sbuts, "type", "") != "PROPERTIES":
        return
    marker = ensure_pin_world()
    if hasattr(sbuts, "outliner_sync"):
        try:
            sbuts.outliner_sync = "NEVER"
        except Exception:
            pass
    try:
        sbuts.pin_id = marker
        sbuts.use_pin_id = True
    except Exception:
        pass
    try:
        if getattr(sbuts, "context", "") != "WORLD":
            sbuts.context = "WORLD"
    except Exception:
        pass


def convert_area_to_workbench(win, screen, area) -> bool:
    if area is None:
        return False
    ensure_foreign_polls_wrapped()
    override = {"area": area}
    if win is not None:
        override["window"] = win
    if screen is not None:
        override["screen"] = screen
    try:
        with bpy.context.temp_override(**override):
            if area.type != "PROPERTIES":
                area.type = "PROPERTIES"
            configure_properties_space_as_workbench(area.spaces.active)
        area.tag_redraw()
        return True
    except Exception:
        traceback.print_exc()
        return False


def _valid_blender_icons() -> set[str] | None:
    try:
        enum_items = bpy.types.UILayout.bl_rna.functions["label"].parameters["icon"].enum_items
        return {e.identifier for e in enum_items}
    except Exception:
        return None


def _rna_enum_map(cls_name: str, prop_name: str) -> dict[str, tuple[str, str, str]]:
    try:
        cls = getattr(bpy.types, cls_name, None)
        if cls is None:
            return {}
        items = cls.bl_rna.properties[prop_name].enum_items
        return {e.identifier: (e.name, e.description, e.icon) for e in items}
    except Exception:
        return {}


def _editor_switcher_items(_self, _context):
    global _EDITOR_ITEMS_CACHE
    valid_icons = _valid_blender_icons()
    space_map = _rna_enum_map("Space", "type")
    dope_modes = _rna_enum_map("SpaceDopeSheetEditor", "ui_mode")
    file_modes = _rna_enum_map("SpaceFileBrowser", "browse_mode")

    def _safe_icon(icon_name: str, fallback: str = "NONE") -> str:
        if valid_icons is None:
            return icon_name or fallback
        if icon_name in valid_icons:
            return icon_name
        return fallback if fallback in valid_icons else "NONE"

    def _entry(ui_id: str, default_name: str, default_icon: str, idx: int, space_key: str = ""):
        name, desc, icon = default_name, "", default_icon
        if space_key and space_key in space_map:
            s_name, s_desc, s_icon = space_map[space_key]
            name = s_name or name
            desc = s_desc or desc
            if s_icon and s_icon != "NONE":
                icon = s_icon
        return (ui_id, name, desc, _safe_icon(icon), idx)

    items: list[tuple] = []
    idx = 1

    # Column 1: General (常规)
    items.append(("", "常规", ""))
    items.append(_entry("VIEW_3D", "3D 视图", "VIEW3D", idx, "VIEW_3D")); idx += 1
    items.append(_entry("IMAGE_EDITOR", "图像编辑器", "IMAGE", idx, "IMAGE_EDITOR")); idx += 1
    items.append(_entry("UV", "UV 编辑器", "UV", idx)); idx += 1
    items.append(_entry("CompositorNodeTree", "合成器", "NODE_COMPOSITING", idx)); idx += 1
    items.append(_entry("TextureNodeTree", "纹理节点", "NODE_TEXTURE", idx)); idx += 1
    items.append(_entry("GeometryNodeTree", "几何节点编辑器", "NODETREE", idx)); idx += 1
    items.append(_entry("ShaderNodeTree", "着色器编辑器", "NODE_MATERIAL", idx)); idx += 1

    seen_trees = {
        "CompositorNodeTree",
        "TextureNodeTree",
        "GeometryNodeTree",
        "ShaderNodeTree",
    }
    items.append(
        (
            WORKBENCH_TREE_TYPE,
            MCPBR_NT_workbench.bl_label,
            MCPBR_NT_workbench.bl_description,
            _safe_icon(MCPBR_NT_workbench.bl_icon, "MATERIAL"),
            0,
        )
    )
    seen_trees.add(WORKBENCH_TREE_TYPE)
    for nt_cls in bpy.types.NodeTree.__subclasses__():
        nt_id = getattr(nt_cls, "bl_idname", "")
        if nt_id and nt_id not in seen_trees:
            seen_trees.add(nt_id)
            nt_label = getattr(nt_cls, "bl_label", nt_id)
            nt_icon = getattr(nt_cls, "bl_icon", "NODETREE")
            items.append((nt_id, nt_label, "", _safe_icon(nt_icon, "NODETREE"), idx))
            idx += 1

    items.append(_entry("SEQUENCE_EDITOR", "视频序列编辑器", "SEQUENCE", idx, "SEQUENCE_EDITOR")); idx += 1
    items.append(_entry("CLIP_EDITOR", "影片剪辑编辑器", "TRACKER", idx, "CLIP_EDITOR")); idx += 1

    # Column 2: Animation (动画)
    items.append(("", "动画", ""))
    items.append(_entry("DOPESHEET", "摄影表", "ACTION", idx, "DOPESHEET_EDITOR")); idx += 1
    if "TIMELINE" in dope_modes:
        items.append(_entry("TIMELINE", "时间线", "TIME", idx)); idx += 1
    items.append(_entry("FCURVES", "曲线编辑器", "GRAPH", idx, "GRAPH_EDITOR")); idx += 1
    items.append(_entry("DRIVERS", "驱动程序", "DRIVER", idx)); idx += 1
    items.append(_entry("NLA_EDITOR", "非线性动画", "NLA", idx, "NLA_EDITOR")); idx += 1

    # Column 3: Scripting (脚本)
    items.append(("", "脚本", ""))
    items.append(_entry("TEXT_EDITOR", "文本编辑器", "TEXT", idx, "TEXT_EDITOR")); idx += 1
    items.append(_entry("CONSOLE", "Python 控制台", "CONSOLE", idx, "CONSOLE")); idx += 1
    items.append(_entry("INFO", "信息", "INFO", idx, "INFO")); idx += 1

    # Column 4: Data (数据)
    items.append(("", "数据", ""))
    items.append(_entry("OUTLINER", "大纲视图", "OUTLINER", idx, "OUTLINER")); idx += 1
    items.append(_entry("PROPERTIES", "属性", "PROPERTIES", idx, "PROPERTIES")); idx += 1
    items.append(_entry("FILES", "文件浏览器", "FILEBROWSER", idx, "FILE_BROWSER")); idx += 1
    if not file_modes or "ASSETS" in file_modes:
        items.append(_entry("ASSETS", "资产浏览器", "ASSET_MANAGER", idx)); idx += 1
    if not space_map or "SPREADSHEET" in space_map:
        items.append(_entry("SPREADSHEET", "电子表格", "SPREADSHEET", idx, "SPREADSHEET")); idx += 1
    items.append(_entry("PREFERENCES", "偏好设置", "PREFERENCES", idx, "PREFERENCES")); idx += 1

    _EDITOR_ITEMS_CACHE = items
    return _EDITOR_ITEMS_CACHE


_FALLBACK_SPACE_TYPES: dict[str, str] = {
    "IMAGE_EDITOR": "IMAGE_EDITOR",
    "UV": "IMAGE_EDITOR",
    "DOPESHEET": "DOPESHEET_EDITOR",
    "TIMELINE": "DOPESHEET_EDITOR",
    "FCURVES": "GRAPH_EDITOR",
    "DRIVERS": "GRAPH_EDITOR",
    "FILES": "FILE_BROWSER",
    "ASSETS": "FILE_BROWSER",
}


def _on_editor_switcher_changed(wm, context):
    global _SWITCHER_GUARD
    if _SWITCHER_GUARD:
        return
    target = getattr(wm, "mc_pbr_editor_switcher", WORKBENCH_TREE_TYPE)
    _SWITCHER_GUARD = True
    try:
        wm.mc_pbr_editor_switcher = WORKBENCH_TREE_TYPE
    finally:
        _SWITCHER_GUARD = False

    if not target or target == WORKBENCH_TREE_TYPE:
        return

    area = getattr(context, "area", None)
    if area is None:
        return

    sbuts = getattr(area.spaces, "active", None)
    _unpin_workbench_space(sbuts)

    if target == "PROPERTIES":
        area.tag_redraw()
        return

    try:
        area.ui_type = target
    except Exception:
        fallback = _FALLBACK_SPACE_TYPES.get(target, target)
        try:
            area.type = fallback
        except Exception:
            traceback.print_exc()


def _iter_all_panel_subclasses(root: type) -> list[type]:
    result: list[type] = []
    seen: set[type] = set()
    stack = list(root.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        result.append(cls)
        stack.extend(cls.__subclasses__())
    return result


def _extract_mro_poll(cls: type):
    for base in cls.__mro__:
        if base is bpy.types.Panel:
            break
        if "poll" in base.__dict__:
            desc = base.__dict__["poll"]
            if isinstance(desc, classmethod):
                return desc.__func__
            if isinstance(desc, staticmethod):
                fn = desc.__func__
                return lambda _subcls, ctx, _f=fn: _f(ctx)
            if callable(desc):
                return desc
            break
    return None


def _make_suppressed_poll(orig_fn):
    def _poll(subcls, context):
        if is_workbench_space(getattr(context, "space_data", None)):
            return False
        if orig_fn is None:
            return True
        return bool(orig_fn(subcls, context))

    return classmethod(_poll)


def _addon_root_package() -> str:
    pkg = __package__ or "mc_pbr_manager"
    return pkg.rsplit(".", 1)[0] if pkg.endswith(".ui") else pkg


def ensure_foreign_polls_wrapped() -> None:
    global _LAST_SUBCLASS_COUNT
    all_subclasses = _iter_all_panel_subclasses(bpy.types.Panel)
    if len(all_subclasses) == _LAST_SUBCLASS_COUNT:
        return

    pkg_prefix = _addon_root_package()
    targets: list[tuple[type, bool, object, object]] = []
    for cls in all_subclasses:
        if "_mc_pbr_orig_poll" in cls.__dict__:
            continue
        mod = getattr(cls, "__module__", "") or ""
        if mod == pkg_prefix or mod.startswith(pkg_prefix + "."):
            continue
        if getattr(cls, "bl_space_type", "") != "PROPERTIES":
            continue
        if getattr(cls, "bl_region_type", "WINDOW") != "WINDOW":
            continue
        if (getattr(cls, "bl_context", "") or "").lower() not in {"world", ""}:
            continue
        had_own = "poll" in cls.__dict__
        own_desc = cls.__dict__.get("poll")
        orig_fn = _extract_mro_poll(cls)
        targets.append((cls, had_own, own_desc, orig_fn))

    for cls, had_own, own_desc, orig_fn in targets:
        try:
            cls._mc_pbr_orig_poll = (had_own, own_desc)
            cls.poll = _make_suppressed_poll(orig_fn)
            _WRAPPED_PANEL_CLASSES.append(cls)
        except Exception:
            pass

    _LAST_SUBCLASS_COUNT = len(all_subclasses)


def _restore_foreign_polls() -> None:
    global _LAST_SUBCLASS_COUNT
    for cls in reversed(_WRAPPED_PANEL_CLASSES):
        saved = cls.__dict__.get("_mc_pbr_orig_poll")
        if saved is None:
            continue
        had_own, own_desc = saved
        try:
            if had_own:
                cls.poll = own_desc
            elif "poll" in cls.__dict__:
                delattr(cls, "poll")
            delattr(cls, "_mc_pbr_orig_poll")
        except Exception:
            pass
    _WRAPPED_PANEL_CLASSES.clear()
    _LAST_SUBCLASS_COUNT = -1


class MCPBR_OT_activate_workbench_here(bpy.types.Operator):
    bl_idname = "mc_pbr.activate_workbench_here"
    bl_label = "切换为 MC PBR 设置面板"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        convert_area_to_workbench(context.window, context.screen, context.area)
        _remove_legacy_node_groups()
        return {"FINISHED"}


class MCPBR_OT_open_workbench_window(bpy.types.Operator):
    bl_idname = "mc_pbr.open_workbench_window"
    bl_label = "打开 MC PBR 工作台独立窗口"
    bl_description = "弹出一个独立的 MC PBR 工作台设置窗口（也可在任意分栏左上角「编辑器类型」中选择 MC PBR 工作台）"
    bl_options = {"REGISTER"}

    def execute(self, context):
        wm = context.window_manager
        before = list(wm.windows)
        bpy.ops.wm.window_new()
        new_win = next((w for w in wm.windows if not any(w == b for b in before)), None)
        if new_win is not None and new_win.screen and len(new_win.screen.areas) > 0:
            convert_area_to_workbench(new_win, new_win.screen, new_win.screen.areas[0])
        return {"FINISHED"}


class _WorkbenchPanelBase:
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "world"

    @classmethod
    def poll(cls, context):
        return is_workbench_space(getattr(context, "space_data", None))


class MCPBR_PT_db_settings(_WorkbenchPanelBase, bpy.types.Panel):
    bl_idname = "MCPBR_PT_db_settings"
    bl_label = "数据库路径配置"
    bl_order = 0

    @classmethod
    def poll(cls, context):
        return super().poll(context) and bool(context.scene.mc_pbr_show_db_settings)

    def draw(self, context):
        panels.draw_db_settings_box(self.layout, context.scene)


class MCPBR_PT_painting(_WorkbenchPanelBase, bpy.types.Panel):
    bl_idname = "MCPBR_PT_painting"
    bl_label = "绘制与调色"
    bl_order = 1

    @classmethod
    def poll(cls, context):
        return super().poll(context) and context.scene.mc_pbr_workbench_tab in {"ALL", "PAINT"}

    def draw(self, context):
        panels.draw_channels_and_palettes(self.layout, context)


class MCPBR_PT_stage(_WorkbenchPanelBase, bpy.types.Panel):
    bl_idname = "MCPBR_PT_stage"
    bl_label = "预览台"
    bl_order = 2

    @classmethod
    def poll(cls, context):
        return super().poll(context) and context.scene.mc_pbr_workbench_tab in {"ALL", "BLOCKS"}

    def draw(self, context):
        panels.draw_stage_controls(self.layout, context)


class MCPBR_PT_blocks(_WorkbenchPanelBase, bpy.types.Panel):
    bl_idname = "MCPBR_PT_blocks"
    bl_label = "方块配对"
    bl_order = 3

    @classmethod
    def poll(cls, context):
        return super().poll(context) and context.scene.mc_pbr_workbench_tab in {"ALL", "BLOCKS"}

    def draw_header_preset(self, context):
        blocks = context.scene.mc_pbr_blocks
        total = len(blocks)
        if total > 0:
            bound = sum(1 for b in blocks if core.is_block_bound(b))
            self.layout.label(text=f"{bound}/{total}")

    def draw(self, context):
        panels.draw_blocks_section(self.layout, context, list_id="wb_blocks")


class MCPBR_PT_sets(_WorkbenchPanelBase, bpy.types.Panel):
    bl_idname = "MCPBR_PT_sets"
    bl_label = "材质资产库"
    bl_order = 4

    @classmethod
    def poll(cls, context):
        return super().poll(context) and context.scene.mc_pbr_workbench_tab in {"ALL", "SETS"}

    def draw_header_preset(self, context):
        self.layout.label(text=str(len(context.scene.mc_pbr_sets)))

    def draw(self, context):
        panels.draw_sets_section(self.layout, context, list_id="wb_sets")


def _draw_workbench_properties_header(layout, context):
    scene = context.scene
    wm = context.window_manager

    sub = layout.row(align=True)
    sub.prop(wm, "mc_pbr_editor_switcher", text="", icon_only=True)

    actions = layout.row(align=True)
    actions.operator("mc_pbr.save_library", text="保存", icon="FILE_TICK")
    actions.operator("mc_pbr.publish_game_db", text="发布到游戏", icon="EXPORT")

    if hasattr(layout, "separator_spacer"):
        layout.separator_spacer()
    else:
        layout.separator()

    layout.prop(
        scene,
        "mc_pbr_show_db_settings",
        text="",
        icon="PREFERENCES",
        toggle=True,
    )


def _prop_header_draw_wrapper(self, context):
    if is_workbench_space(getattr(context, "space_data", None)):
        _draw_workbench_properties_header(self.layout, context)
        return
    if _ORIG_PROP_HEADER_DRAW is not None:
        _ORIG_PROP_HEADER_DRAW(self, context)


def _prop_nav_draw_wrapper(self, context):
    if is_workbench_space(getattr(context, "space_data", None)):
        col = self.layout.column(align=True)
        col.scale_x = 1.4
        col.scale_y = 1.4
        col.prop(context.scene, "mc_pbr_workbench_tab", expand=True, icon_only=True)
        return
    if _ORIG_PROP_NAV_DRAW is not None:
        _ORIG_PROP_NAV_DRAW(self, context)


def _node_header_draw_wrapper(self, context):
    snode = getattr(context, "space_data", None)
    if getattr(snode, "tree_type", "") == WORKBENCH_TREE_TYPE:
        self.layout.template_header()
        self.layout.operator(
            "mc_pbr.activate_workbench_here",
            text="打开 MC PBR 工作台",
            icon="MATERIAL",
        )
        return
    if _ORIG_NODE_HEADER_DRAW is not None:
        _ORIG_NODE_HEADER_DRAW(self, context)


def _draw_window_menu_item(self, context):
    self.layout.separator()
    self.layout.operator("mc_pbr.open_workbench_window", icon="MATERIAL")


def _restore_draw_hook(cls, wrapper, orig):
    if cls is None or orig is None:
        return
    funcs = getattr(cls.draw, "_draw_funcs", None)
    if isinstance(funcs, list) and wrapper in funcs:
        funcs[funcs.index(wrapper)] = orig
    else:
        cls.draw = orig


def _tick():
    try:
        from .models import follow_active
        follow_active()
        ensure_foreign_polls_wrapped()
        wm = getattr(bpy.context, "window_manager", None)
        if wm is None:
            return 0.08
        converted_any = False
        for win in wm.windows:
            screen = win.screen
            if screen is None:
                continue
            for area in list(screen.areas):
                active_space = area.spaces.active
                if area.type == "NODE_EDITOR":
                    if getattr(active_space, "tree_type", "") == WORKBENCH_TREE_TYPE:
                        if convert_area_to_workbench(win, screen, area):
                            converted_any = True
                elif area.type == "PROPERTIES":
                    if (
                        is_workbench_space(active_space)
                        and getattr(active_space, "context", "") != "WORLD"
                    ):
                        try:
                            active_space.context = "WORLD"
                            area.tag_redraw()
                        except Exception:
                            pass
                else:
                    for sp in area.spaces:
                        if sp != active_space and is_workbench_space(sp):
                            _unpin_workbench_space(sp)
        if converted_any:
            _remove_legacy_node_groups()
    except Exception:
        traceback.print_exc()
    return 0.08


CLASSES = (
    MCPBR_NT_workbench,
    MCPBR_OT_activate_workbench_here,
    MCPBR_OT_open_workbench_window,
    MCPBR_PT_db_settings,
    MCPBR_PT_painting,
    MCPBR_PT_stage,
    MCPBR_PT_blocks,
    MCPBR_PT_sets,
)


def register():
    global _ORIG_PROP_HEADER_DRAW, _ORIG_PROP_NAV_DRAW, _ORIG_NODE_HEADER_DRAW
    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.WindowManager.mc_pbr_editor_switcher = EnumProperty(
        name="编辑器类型",
        description="当前编辑器类型（点击切换至其它独立编辑器，包括原版「属性」面板）",
        items=_editor_switcher_items,
        update=_on_editor_switcher_changed,
    )

    ensure_foreign_polls_wrapped()

    prop_header = getattr(bpy.types, "PROPERTIES_HT_header", None)
    if prop_header is not None and _ORIG_PROP_HEADER_DRAW is None:
        _ORIG_PROP_HEADER_DRAW = prop_header.draw
        prop_header.draw = _prop_header_draw_wrapper

    prop_nav = getattr(bpy.types, "PROPERTIES_PT_navigation_bar", None)
    if prop_nav is not None and _ORIG_PROP_NAV_DRAW is None:
        _ORIG_PROP_NAV_DRAW = prop_nav.draw
        prop_nav.draw = _prop_nav_draw_wrapper

    node_header = getattr(bpy.types, "NODE_HT_header", None)
    if node_header is not None and _ORIG_NODE_HEADER_DRAW is None:
        _ORIG_NODE_HEADER_DRAW = node_header.draw
        node_header.draw = _node_header_draw_wrapper

    win_menu = getattr(bpy.types, "TOPBAR_MT_window", None)
    if win_menu is not None:
        win_menu.append(_draw_window_menu_item)

    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.08, persistent=True)


def unregister():
    global _ORIG_PROP_HEADER_DRAW, _ORIG_PROP_NAV_DRAW, _ORIG_NODE_HEADER_DRAW
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)

    win_menu = getattr(bpy.types, "TOPBAR_MT_window", None)
    if win_menu is not None:
        try:
            win_menu.remove(_draw_window_menu_item)
        except Exception:
            pass

    _restore_draw_hook(
        getattr(bpy.types, "NODE_HT_header", None),
        _node_header_draw_wrapper,
        _ORIG_NODE_HEADER_DRAW,
    )
    _ORIG_NODE_HEADER_DRAW = None

    _restore_draw_hook(
        getattr(bpy.types, "PROPERTIES_PT_navigation_bar", None),
        _prop_nav_draw_wrapper,
        _ORIG_PROP_NAV_DRAW,
    )
    _ORIG_PROP_NAV_DRAW = None

    _restore_draw_hook(
        getattr(bpy.types, "PROPERTIES_HT_header", None),
        _prop_header_draw_wrapper,
        _ORIG_PROP_HEADER_DRAW,
    )
    _ORIG_PROP_HEADER_DRAW = None

    _restore_foreign_polls()

    if hasattr(bpy.types.WindowManager, "mc_pbr_editor_switcher"):
        delattr(bpy.types.WindowManager, "mc_pbr_editor_switcher")

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
