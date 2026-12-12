"""RNA properties and list widgets for texture sets and block face assignments."""
import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from . import channels


def _on_active_index_changed(self, context):
    from . import core

    core.on_active_index_changed(self)


def _on_active_channel_changed(self, context):
    from . import core

    core.on_active_channel_changed(self)


def _on_active_block_changed(self, context):
    from . import core

    core.on_active_block_changed(self)


def _on_set_normal_changed(self, context):
    from . import core

    core.on_set_normal_changed(self)


def _on_block_face_changed(self, context):
    from . import core

    core.on_block_face_changed(self)


def _on_block_show_faces_changed(self, context):
    from . import core

    core.on_block_show_faces_changed(self)


def _on_channel_usage_changed(self, context):
    from . import core

    core.on_channel_usage_changed(self)


class MCPBRTextureSet(bpy.types.PropertyGroup):
    name: StringProperty(name="Name", default="block")
    usage: StringProperty(name="材质用途", default="all")
    resolution: IntProperty(name="Resolution", default=32, min=8, max=2048)
    source_dir: StringProperty(name="Source Directory", default="")

    albedo: PointerProperty(type=bpy.types.Image)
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
        description="Height 模式从高度图生成法线；Image 模式使用 MC_Normal 图",
        items=(
            ("HEIGHT", "Height", "按相邻像素的高度差预览凹凸，不平滑像素边缘"),
            ("IMAGE", "Normal Map", "使用 MC_Normal 法线图（OpenGL 内部约定）"),
        ),
        default="HEIGHT",
        update=_on_set_normal_changed,
    )
    normal_strength: FloatProperty(
        name="Normal Strength",
        description="高度转法线/法线贴图的强度",
        default=1.0,
        min=0.0,
        max=10.0,
        update=_on_set_normal_changed,
    )

    use_albedo: BoolProperty(name="Color", default=True)
    use_normal: BoolProperty(name="Normal", default=True, update=_on_channel_usage_changed)
    use_height: BoolProperty(name="Height", default=False, update=_on_channel_usage_changed)
    use_ao: BoolProperty(name="AO", default=False, update=_on_channel_usage_changed)
    use_roughness: BoolProperty(name="Roughness", default=False, update=_on_channel_usage_changed)
    use_metallic: BoolProperty(name="Metallic", default=False, update=_on_channel_usage_changed)
    use_f0: BoolProperty(name="F0", default=False, update=_on_channel_usage_changed)
    use_emissive: BoolProperty(name="Emissive", default=False, update=_on_channel_usage_changed)


class MCPBRBlock(bpy.types.PropertyGroup):
    name: StringProperty(name="Block Name", default="block")
    resolution: IntProperty(name="Resolution", default=0, min=0, max=2048)
    show_faces: BoolProperty(
        name="六个面独立材质",
        default=False,
        update=_on_block_show_faces_changed,
    )

    all_set: StringProperty(
        name="All Faces",
        description="所有面的默认 Texture Set（按名称引用）",
        default="",
        update=_on_block_face_changed,
    )
    top_set: StringProperty(default="", update=_on_block_face_changed)
    bottom_set: StringProperty(default="", update=_on_block_face_changed)
    front_set: StringProperty(default="", update=_on_block_face_changed)
    back_set: StringProperty(default="", update=_on_block_face_changed)
    left_set: StringProperty(default="", update=_on_block_face_changed)
    right_set: StringProperty(default="", update=_on_block_face_changed)


class MCPBR_UL_sets(bpy.types.UIList):
    bl_idname = "MCPBR_UL_sets"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.label(text=item.name or "未命名", icon="IMAGE_DATA")
            row.label(text=f"{item.resolution}px")
        else:
            layout.label(text=item.name or "未命名", icon="IMAGE_DATA")


class MCPBR_UL_blocks(bpy.types.UIList):
    bl_idname = "MCPBR_UL_blocks"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.label(text=item.name or "未命名", icon="MESH_DATA")
            if item.all_set:
                row.label(text=item.all_set)
        else:
            layout.label(text=item.name or "未命名", icon="MESH_DATA")


def _on_relief_changed(scene, context):
    from . import core, relief, studio
    if scene.mc_pbr_relief and core.active_block(scene):
        studio.ensure_studio(scene)
        core.apply_block_preview(scene)
    relief.sync(scene)


SCENE_PROPS = (
    "mc_pbr_relief",
    "mc_pbr_sets",
    "mc_pbr_active_index",
    "mc_pbr_active_channel",
    "mc_pbr_blocks",
    "mc_pbr_active_block_index",
    "mc_pbr_export_root",
    "mc_pbr_last_export",
    "mc_pbr_status",
    "mc_pbr_last_resolution",
)


def register():
    for cls in (MCPBRTextureSet, MCPBRBlock, MCPBR_UL_sets, MCPBR_UL_blocks):
        bpy.utils.register_class(cls)

    bpy.types.Scene.mc_pbr_sets = CollectionProperty(type=MCPBRTextureSet)
    bpy.types.Scene.mc_pbr_relief = BoolProperty(
        name="像素几何浮雕", description="对整个预览台的方块材质应用高度：128 不动，0 内缩、255 外凸，最大位移为方块边长的 1/16", update=_on_relief_changed)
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
    bpy.types.Scene.mc_pbr_export_root = StringProperty(
        name="导出目录",
        subtype="DIR_PATH",
        default="//exports/labpbr/",
    )
    bpy.types.Scene.mc_pbr_last_export = StringProperty(name="上次导出", default="")
    bpy.types.Scene.mc_pbr_status = StringProperty(name="状态", default="")
    bpy.types.Scene.mc_pbr_last_resolution = StringProperty(
        name="上次分辨率",
        default="16",
    )


def unregister():
    for attr in SCENE_PROPS:
        if hasattr(bpy.types.Scene, attr):
            delattr(bpy.types.Scene, attr)
    for cls in (MCPBR_UL_blocks, MCPBR_UL_sets, MCPBRBlock, MCPBRTextureSet):
        bpy.utils.unregister_class(cls)
