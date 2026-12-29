"""RNA properties and list widgets for the dual-SQLite MC PBR workflow."""
from __future__ import annotations

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from ..domain import channels, records


class MCPBRPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__.rsplit('.', 1)[0]
    minecraft: StringProperty(name="游戏校验程序", subtype="FILE_PATH",
                              description="选择可信的 minecraft 可执行文件；仅手动检查或发布时运行")

    def draw(self, context):
        self.layout.prop(self, "minecraft")


def _on_active_index_changed(self, context):
    from .. import core

    core.on_active_index_changed(self)


def _on_active_channel_changed(self, context):
    from .. import core

    core.on_active_channel_changed(self)


def _on_active_block_changed(self, context):
    from .. import core

    core.on_active_block_changed(self)


def _on_set_normal_changed(self, context):
    from .. import core

    core.on_set_normal_changed(self)


def _on_block_face_changed(self, context):
    from .. import core

    core.on_block_face_changed(self)


def _on_block_show_faces_changed(self, context):
    from .. import core

    core.on_block_show_faces_changed(self)


def _on_channel_usage_changed(self, context):
    from .. import core

    core.on_channel_usage_changed(self)


def _on_library_db_changed(self, context):
    from .. import core

    core.on_library_db_changed(self)


def _on_game_db_changed(self, context):
    from .. import core

    core.load_roster(self)


class MCPBRTextureSet(bpy.types.PropertyGroup):
    name: StringProperty(name="Name", default="material")
    resolution: IntProperty(name="Resolution", default=16, min=16, max=128)

    albedo: PointerProperty(type=bpy.types.Image)
    opacity: PointerProperty(type=bpy.types.Image)
    normal: PointerProperty(type=bpy.types.Image)
    height: PointerProperty(type=bpy.types.Image)
    ao: PointerProperty(type=bpy.types.Image)
    roughness: PointerProperty(type=bpy.types.Image)
    metallic: PointerProperty(type=bpy.types.Image)
    f0: PointerProperty(type=bpy.types.Image)
    emissive: PointerProperty(type=bpy.types.Image)

    material: PointerProperty(type=bpy.types.Material)

    normal_mode: EnumProperty(
        name="Normal Mode",
        description="Height 模式从高度图按固定物理基准预览凹凸；Image 模式使用法线贴图",
        items=(
            ("HEIGHT", "Height", "按相邻像素高度差预览凹凸（固定 ±1/64 方块基准），不平滑像素边缘"),
            ("IMAGE", "Normal Map", "使用法线通道贴图按 1:1 原始强度预览"),
        ),
        default="HEIGHT",
        update=_on_set_normal_changed,
    )

    use_albedo: BoolProperty(name="Color", default=True)
    use_opacity: BoolProperty(name="Opacity", default=False, update=_on_channel_usage_changed)
    use_normal: BoolProperty(name="Normal", default=True, update=_on_channel_usage_changed)
    use_height: BoolProperty(name="Height", default=False, update=_on_channel_usage_changed)
    use_ao: BoolProperty(name="AO", default=False, update=_on_channel_usage_changed)
    use_roughness: BoolProperty(name="Roughness", default=False, update=_on_channel_usage_changed)
    use_metallic: BoolProperty(name="Metallic", default=False, update=_on_channel_usage_changed)
    use_f0: BoolProperty(name="F0", default=False, update=_on_channel_usage_changed)
    use_emissive: BoolProperty(name="Emissive", default=False, update=_on_channel_usage_changed)


class MCPBRBlock(bpy.types.PropertyGroup):
    block_id: StringProperty(name="Block ID", default="")
    name: StringProperty(name="Block Name", default="block")
    resolution: IntProperty(name="Resolution", default=0, min=0, max=128)
    translucent: BoolProperty(
        name="半透明管线方块",
        description="由游戏方块注册表声明是否走透明渲染管线（只读，由 minecraft roster 同步）",
        default=False,
    )
    show_faces: BoolProperty(
        name="六个面独立材质",
        default=False,
        update=_on_block_show_faces_changed,
    )

    all_set: StringProperty(
        name="All Faces",
        description="六个面共用的材质资产名",
        default="",
        update=_on_block_face_changed,
    )
    top_set: StringProperty(default="", update=_on_block_face_changed)
    bottom_set: StringProperty(default="", update=_on_block_face_changed)
    front_set: StringProperty(default="", update=_on_block_face_changed)
    back_set: StringProperty(default="", update=_on_block_face_changed)
    left_set: StringProperty(default="", update=_on_block_face_changed)
    right_set: StringProperty(default="", update=_on_block_face_changed)


class MCPBRColorEntry(bpy.types.PropertyGroup):
    hex_color: StringProperty(name="Hex Color", default="#808080")


class MCPBR_UL_sets(bpy.types.UIList):
    bl_idname = "MCPBR_UL_sets"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        uses = records.material_use_count(data, item.name)
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.label(
                text=item.name or "未命名",
                icon="CHECKMARK" if uses > 0 else "IMAGE_DATA",
            )
            sub = row.row(align=True)
            sub.alignment = "RIGHT"
            sub.enabled = uses > 0
            tag = f"{item.resolution}px · {uses}块" if uses > 0 else f"{item.resolution}px"
            if records.set_has_opacity(item):
                tag = f"{tag} · 半透明"
            sub.label(text=tag)
        else:
            layout.label(text=item.name or "未命名", icon="IMAGE_DATA")


class MCPBR_UL_blocks(bpy.types.UIList):
    bl_idname = "MCPBR_UL_blocks"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        bid = records.block_id_of(item) or "未命名"
        is_trans = bool(getattr(item, "translucent", False))
        label = f"{bid} [半透明]" if is_trans else bid
        bound = records.is_block_bound(item)
        summary = records.block_binding_summary(item)
        if bound and item.resolution:
            summary = f"{summary} · {item.resolution}px"
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.label(
                text=label,
                icon="CHECKMARK" if bound else ("SHADING_RENDERED" if is_trans else "MESH_CUBE"),
            )
            sub = row.row(align=True)
            sub.alignment = "RIGHT"
            sub.enabled = bound
            sub.label(text=summary)
        else:
            layout.label(text=label, icon="CHECKMARK" if bound else "MESH_CUBE")

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        mode = getattr(data, "mc_pbr_block_filter", "ALL")
        needle = (self.filter_name or "").strip().lower()
        bitflag = self.bitflag_filter_item
        flt_flags = []
        for item in items:
            bound = records.is_block_bound(item)
            if mode == "BOUND" and not bound:
                flt_flags.append(0)
                continue
            if mode == "UNBOUND" and bound:
                flt_flags.append(0)
                continue
            if needle:
                bid = records.block_id_of(item).lower()
                summary = records.block_binding_summary(item).lower()
                trans_tag = "半透明 translucent" if getattr(item, "translucent", False) else ""
                if needle not in bid and needle not in summary and needle not in trans_tag:
                    flt_flags.append(0)
                    continue
            flt_flags.append(bitflag)
        return flt_flags, []


def _on_relief_changed(scene, context):
    from .. import core
    from ..studio import relief, stage

    if scene.mc_pbr_relief and core.active_block(scene):
        stage.ensure_studio(scene)
        core.apply_block_preview(scene)
    relief.sync(scene)


SCENE_PROPS = (
    "mc_pbr_relief",
    "mc_pbr_sets",
    "mc_pbr_active_index",
    "mc_pbr_active_channel",
    "mc_pbr_blocks",
    "mc_pbr_active_block_index",
    "mc_pbr_block_filter",
    "mc_pbr_library_db",
    "mc_pbr_game_db",
    "mc_pbr_status",
    "mc_pbr_last_resolution",
    "mc_pbr_used_colors",
    "mc_pbr_show_db_settings",
    "mc_pbr_preview_target",
    "mc_pbr_workbench_tab",
)


def register():
    for cls in (MCPBRPreferences, MCPBRTextureSet, MCPBRBlock, MCPBRColorEntry, MCPBR_UL_sets, MCPBR_UL_blocks):
        bpy.utils.register_class(cls)

    bpy.types.Scene.mc_pbr_sets = CollectionProperty(type=MCPBRTextureSet)
    bpy.types.Scene.mc_pbr_used_colors = CollectionProperty(type=MCPBRColorEntry)
    bpy.types.Scene.mc_pbr_show_db_settings = BoolProperty(
        name="数据库路径配置",
        description="展开或收起资产母库与游戏资源库路径及同步按钮",
        default=False,
    )
    bpy.types.Scene.mc_pbr_preview_target = EnumProperty(
        name="预览目标",
        items=(
            ("BLOCK", "当前方块", ""),
            ("SET", "当前材质", ""),
        ),
        default="BLOCK",
    )
    bpy.types.Scene.mc_pbr_workbench_tab = EnumProperty(
        name="工作台分类",
        items=(
            ("ALL", "全部", "一页显示全部 MC PBR 设置面板", "MATERIAL", 0),
            ("PAINT", "绘制与调色", "仅显示材质通道绘制、法线与双调色盘", "BRUSH_DATA", 1),
            ("BLOCKS", "方块与预览", "仅显示 3D 预览台与游戏方块配对", "MESH_CUBE", 2),
            ("SETS", "材质资产库", "仅显示材质资产母库管理", "IMAGE_DATA", 3),
        ),
        default="ALL",
    )
    bpy.types.Scene.mc_pbr_relief = BoolProperty(
        name="像素几何浮雕",
        description="对整个预览台的方块材质应用高度：128 不动，0 内缩、255 外凸，最大位移为方块边长的 1/64",
        update=_on_relief_changed,
    )
    bpy.types.Scene.mc_pbr_active_index = IntProperty(
        name="Active Texture Set",
        default=0,
        update=_on_active_index_changed,
    )
    bpy.types.Scene.mc_pbr_active_channel = EnumProperty(
        name="Active Channel",
        items=channels.CHANNEL_ITEMS,
        default="albedo",
        update=_on_active_channel_changed,
    )
    bpy.types.Scene.mc_pbr_blocks = CollectionProperty(type=MCPBRBlock)
    bpy.types.Scene.mc_pbr_active_block_index = IntProperty(
        name="Active Block",
        default=0,
        update=_on_active_block_changed,
    )
    bpy.types.Scene.mc_pbr_block_filter = EnumProperty(
        name="名单筛选",
        items=(
            ("ALL", "全部", "显示游戏资源库中的全部方块"),
            ("BOUND", "已配对", "仅显示已分配材质的方块"),
            ("UNBOUND", "未配对", "仅显示尚未分配材质的方块"),
        ),
        default="ALL",
    )
    bpy.types.Scene.mc_pbr_library_db = StringProperty(
        name="资产母库 (.sqlite)",
        description="独立存放所有已完成、未完成及未分配材质纯二进制通道数据的 SQLite 资产库",
        subtype="FILE_PATH",
        options={"PATH_SUPPORTS_BLEND_RELATIVE"},
        default=records.DEFAULT_LIBRARY_DB,
        update=_on_library_db_changed,
    )
    bpy.types.Scene.mc_pbr_game_db = StringProperty(
        name="游戏资源库 (.sqlite)",
        description="由 minecraft roster 初始化的 v2 游戏包，发布标准 GLB、PNG 和面绑定",
        subtype="FILE_PATH",
        options={"PATH_SUPPORTS_BLEND_RELATIVE"},
        default=records.DEFAULT_GAME_DB,
        update=_on_game_db_changed,
    )
    bpy.types.Scene.mc_pbr_status = StringProperty(name="状态", default="")
    bpy.types.Scene.mc_pbr_last_resolution = StringProperty(
        name="上次分辨率",
        default="16",
    )


def unregister():
    for attr in SCENE_PROPS:
        if hasattr(bpy.types.Scene, attr):
            delattr(bpy.types.Scene, attr)
    for cls in (MCPBR_UL_blocks, MCPBR_UL_sets, MCPBRColorEntry, MCPBRBlock, MCPBRTextureSet, MCPBRPreferences):
        bpy.utils.unregister_class(cls)
