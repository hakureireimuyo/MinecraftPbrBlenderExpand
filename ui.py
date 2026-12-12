"""Sidebar UI and operators for texture sets, blocks, and face assignments."""
import os
import traceback

import bpy
from bpy.props import EnumProperty, StringProperty

from . import channels, core, stacks, studio


RESOLUTION_ITEMS = (
    ("16", "16 x 16", ""),
    ("32", "32 x 32", ""),
    ("64", "64 x 64", ""),
    ("128", "128 x 128", ""),
)


class MCPBR_OT_new_set(bpy.types.Operator):
    bl_idname = "mc_pbr.new_set"
    bl_label = "新建材质"
    bl_description = "创建一个指定分辨率的材质；创建后分辨率不可更改"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="材质名", default="new_texture")
    resolution: EnumProperty(name="尺寸", items=RESOLUTION_ITEMS, default="16")

    def invoke(self, context, event):
        last = context.scene.mc_pbr_last_resolution
        if last in {"16", "32", "64", "128"}:
            self.resolution = last
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        try:
            item = core.create_set(context.scene, self.name, int(self.resolution))
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "创建失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已创建 {item.name}")
        return {"FINISHED"}


class MCPBR_OT_duplicate_set(bpy.types.Operator):
    bl_idname = "mc_pbr.duplicate_set"
    bl_label = "复制材质"
    bl_description = "复制当前激活材质"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        item = core.duplicate_set(context.scene)
        if item is None:
            self.report({"WARNING"}, "没有激活的材质")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已复制为 {item.name}")
        return {"FINISHED"}


class MCPBR_OT_rename_set(bpy.types.Operator):
    bl_idname = "mc_pbr.rename_set"
    bl_label = "重命名材质"
    bl_description = "重命名当前材质、源文件夹并更新方块引用"
    bl_options = {"REGISTER", "UNDO"}

    new_name: StringProperty(name="新名称", default="")

    def invoke(self, context, event):
        item = core.active_set(context.scene)
        if item is None:
            self.report({"WARNING"}, "没有激活的材质")
            return {"CANCELLED"}
        self.new_name = item.name
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        item = core.active_set(context.scene)
        if item is None:
            self.report({"WARNING"}, "没有激活的材质")
            return {"CANCELLED"}
        if not self.new_name.strip():
            self.report({"WARNING"}, "名称不能为空")
            return {"CANCELLED"}
        try:
            renamed = core.rename_set(
                context.scene, context.scene.mc_pbr_active_index, self.new_name
            )
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "重命名失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已重命名为 {renamed.name}")
        return {"FINISHED"}


class MCPBR_OT_delete_set(bpy.types.Operator):
    bl_idname = "mc_pbr.delete_set"
    bl_label = "删除当前材质？"
    bl_description = "删除当前材质的数据；外部源文件会保留"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        if len(context.scene.mc_pbr_sets) == 0:
            self.report({"WARNING"}, "没有材质")
            return {"CANCELLED"}
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        core.delete_set(context.scene)
        return {"FINISHED"}


class MCPBR_OT_paint_channel(bpy.types.Operator):
    bl_idname = "mc_pbr.paint_channel"
    bl_label = "切换绘制通道"
    bl_description = "点击左侧圆点，把 Image Editor 切到这个通道"
    bl_options = {"REGISTER"}

    channel: EnumProperty(name="Channel", items=channels.CHANNEL_ITEMS, default="albedo")

    def execute(self, context):
        item = core.active_set(context.scene)
        if item is None:
            self.report({"WARNING"}, "没有激活的材质")
            return {"CANCELLED"}
        enabled = self.channel == "albedo" or bool(
            getattr(item, "use_{:s}".format(self.channel), True)
        )
        if not enabled:
            self.report({"WARNING"}, "这个通道未启用")
            return {"CANCELLED"}
        if getattr(item, self.channel, None) is None:
            self.report({"WARNING"}, "这个通道还没有图像")
            return {"CANCELLED"}
        has_editor = core.paint_channel(context.scene, self.channel)
        if has_editor:
            self.report({"INFO"}, f"当前通道: {self.channel}")
        else:
            self.report({"INFO"}, "请打开一个 Image Editor 绘制")
        return {"FINISHED"}


class MCPBR_OT_reset_channel(bpy.types.Operator):
    bl_idname = "mc_pbr.reset_channel"
    bl_label = "恢复默认贴图"
    bl_description = "把这个通道恢复为默认贴图"
    bl_options = {"REGISTER", "UNDO"}

    channel: EnumProperty(name="Channel", items=channels.CHANNEL_ITEMS, default="albedo")

    def execute(self, context):
        if not core.reset_channel(context.scene, self.channel):
            self.report({"WARNING"}, "通道未启用或没有图像")
            return {"CANCELLED"}
        self.report({"INFO"}, "已恢复默认贴图")
        return {"FINISHED"}


class MCPBR_OT_export_active(bpy.types.Operator):
    bl_idname = "mc_pbr.export_active"
    bl_label = "导出当前材质"
    bl_description = "把当前材质打包成 LabPBR _n/_s"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            paths = core.export_active(context.scene)
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "导出失败，查看系统控制台")
            return {"CANCELLED"}
        if not paths:
            self.report({"WARNING"}, "没有可导出的材质")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已导出 {len(paths)} 个文件")
        return {"FINISHED"}


class MCPBR_OT_export_all(bpy.types.Operator):
    bl_idname = "mc_pbr.export_all"
    bl_label = "导出全部"
    bl_description = "按 Block 面关系导出并写 blocks.json + manifest.json"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            paths = core.export_all(context.scene)
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "导出失败，查看系统控制台")
            return {"CANCELLED"}
        if not paths:
            self.report({"WARNING"}, "没有可导出的材质")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已导出 {len(paths)} 个文件")
        return {"FINISHED"}


class MCPBR_OT_register_current(bpy.types.Operator):
    bl_idname = "mc_pbr.register_current"
    bl_label = "从当前工作台注册"
    bl_description = "把现有的 8 张 MC_ 图像注册为一个材质"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if len(context.scene.mc_pbr_sets) > 0:
            self.report({"INFO"}, "已经有材质")
            return {"FINISHED"}
        item = core.ensure_current_set(context.scene)
        if item is None:
            self.report({"WARNING"}, "没有找到可注册的 MC_ 图像")
            return {"CANCELLED"}
        core.apply_active_set(context.scene)
        self.report({"INFO"}, f"已注册 {item.name}")
        return {"FINISHED"}


class MCPBR_OT_reset_preview_view(bpy.types.Operator):
    bl_idname = "mc_pbr.reset_preview_view"
    bl_label = "复位到当前方块"
    bl_description = "恢复当前方块的三面预览视角，不退出绘制或切换贴图"

    target: EnumProperty(
        name="预览对象",
        items=(("block", "当前方块", ""),) + tuple((key, label, "") for key, label, _ in stacks.LAYOUTS),
        default="block", options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        return core.active_block(context.scene) is not None and studio.preview_area(context) is not None

    def execute(self, context):
        area = studio.preview_area(context)
        window = next(r for r in area.regions if r.type == "WINDOW")
        with context.temp_override(area=area, region=window):
            cube = studio.preview_cube(context.scene)
            sample = studio.stack_object(context.scene, self.target) if self.target != "block" else None
            if cube is None or (self.target != "block" and sample is None):
                cube = studio.ensure_studio(context.scene)
                core.apply_block_preview(context.scene)
                sample = studio.stack_object(context.scene, self.target)
            studio.frame_studio(context, cube, cube_only=True, sample=sample)
        return {"FINISHED"}


class MCPBR_OT_refresh_preview(bpy.types.Operator):
    bl_idname = "mc_pbr.refresh_preview"
    bl_label = "刷新预览"
    bl_description = "重新应用当前材质、面分配和预览"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if core.active_set(context.scene) is not None:
            cube = studio.ensure_studio(context.scene)
            studio.frame_studio(context, cube)
        core.apply_active_set(context.scene)
        core.apply_channel(context.scene, set_editor=False)
        self.report({"INFO"}, "预览已刷新")
        return {"FINISHED"}


class MCPBR_OT_open_export_folder(bpy.types.Operator):
    bl_idname = "mc_pbr.open_export_folder"
    bl_label = "打开导出目录"
    bl_description = "在文件管理器中打开导出目录"
    bl_options = {"REGISTER"}

    def execute(self, context):
        path = core.export_root_abs(context.scene)
        try:
            os.makedirs(path, exist_ok=True)
            os.startfile(path)  # Windows
        except Exception:
            try:
                bpy.ops.wm.path_open(filepath=path)
            except Exception:
                traceback.print_exc()
                self.report({"ERROR"}, "无法打开目录")
                return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_new_block(bpy.types.Operator):
    bl_idname = "mc_pbr.new_block"
    bl_label = "新建方块与材质"
    bl_description = "选择分辨率，同时创建方块和该分辨率的默认材质"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="方块名", default="new_block")
    resolution: EnumProperty(name="尺寸", items=RESOLUTION_ITEMS, default="16")

    def invoke(self, context, event):
        last = context.scene.mc_pbr_last_resolution
        if last in {"16", "32", "64", "128"}:
            self.resolution = last
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        try:
            block = core.create_block_with_material(
                context.scene, self.name, int(self.resolution)
            )
            studio.frame_studio(context, studio.preview_cube(context.scene))
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "创建失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已创建方块 {block.name}")
        return {"FINISHED"}


class MCPBR_OT_delete_block(bpy.types.Operator):
    bl_idname = "mc_pbr.delete_block"
    bl_label = "删除当前方块？"
    bl_description = "删除方块记录；不会删除任何材质"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        if len(context.scene.mc_pbr_blocks) == 0:
            self.report({"WARNING"}, "没有方块")
            return {"CANCELLED"}
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        core.delete_block(context.scene)
        return {"FINISHED"}


class MCPBR_OT_clear_face(bpy.types.Operator):
    bl_idname = "mc_pbr.clear_face"
    bl_label = "清空面材质"
    bl_description = "清空这个面的独立覆盖，回退到 All"
    bl_options = {"REGISTER", "UNDO"}

    face: EnumProperty(
        name="Face",
        items=tuple((face, channels.FACE_LABELS[face], "") for face in channels.FACE_SLOTS),
    )

    def execute(self, context):
        if not core.clear_block_face(context.scene, self.face):
            self.report({"WARNING"}, "没有激活的方块")
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_PT_blocks(bpy.types.Panel):
    bl_idname = "MCPBR_PT_blocks"
    bl_label = "MC PBR 方块与材质"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MC PBR"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        row = layout.row()
        row.template_list(
            "MCPBR_UL_blocks",
            "",
            scene,
            "mc_pbr_blocks",
            scene,
            "mc_pbr_active_block_index",
            rows=4,
        )
        col = row.column(align=True)
        col.operator("mc_pbr.new_block", text="", icon="ADD")
        col.operator("mc_pbr.delete_block", text="", icon="REMOVE")

        block = core.active_block(scene)
        if block is None:
            return

        layout.prop(block, "name", text="方块")
        layout.operator("mc_pbr.reset_preview_view", icon="VIEWZOOM").target = "block"
        row = layout.row(align=True)
        for key, label, _ in stacks.LAYOUTS:
            row.operator("mc_pbr.reset_preview_view", text=label).target = key
        layout.prop(scene, "mc_pbr_relief")
        layout.label(
            text="分辨率: {:d}px".format(block.resolution) if block.resolution else "分辨率: 未定",
            icon="INFO",
        )
        layout.prop(block, "show_faces", text="六个面独立材质")

        if block.show_faces:
            for face in channels.FACE_SLOTS:
                row = layout.row(align=True)
                row.prop_search(
                    block,
                    "{}_set".format(face),
                    scene,
                    "mc_pbr_sets",
                    text=channels.FACE_LABELS[face],
                )
                op = row.operator("mc_pbr.clear_face", text="", icon="X")
                op.face = face
        else:
            layout.prop_search(block, "all_set", scene, "mc_pbr_sets", text="材质")


class MCPBR_PT_sets(bpy.types.Panel):
    bl_idname = "MCPBR_PT_sets"
    bl_label = "MC PBR 材质"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MC PBR"
    bl_order = 1

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        row = layout.row()
        row.template_list(
            "MCPBR_UL_sets",
            "",
            scene,
            "mc_pbr_sets",
            scene,
            "mc_pbr_active_index",
            rows=6,
        )
        col = row.column(align=True)
        col.operator("mc_pbr.new_set", text="", icon="ADD")
        col.operator("mc_pbr.duplicate_set", text="", icon="DUPLICATE")
        col.operator("mc_pbr.delete_set", text="", icon="REMOVE")

        if len(scene.mc_pbr_sets) == 0:
            layout.operator("mc_pbr.register_current", text="从当前工作台注册", icon="IMPORT")


class MCPBR_PT_active(bpy.types.Panel):
    bl_idname = "MCPBR_PT_active"
    bl_label = "当前材质"
    bl_parent_id = "MCPBR_PT_sets"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MC PBR"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        item = core.active_set(scene)
        if item is None:
            layout.label(text="请先新建或选择一个材质", icon="INFO")
            return

        preview = layout.box()
        preview.label(text="法线预览", icon="NORMALS_FACE")
        preview.prop(item, "normal_mode", text="模式")
        preview.prop(item, "normal_strength", text="强度")

        row = layout.row(align=True)
        row.label(text=f"{item.name}   {item.resolution}x{item.resolution}", icon="IMAGE_DATA")
        row.operator("mc_pbr.rename_set", text="重命名", icon="OUTLINER_DATA_FONT")

        layout.label(text="源图通道")
        for channel in channels.CHANNELS:
            key = channel["key"]
            enabled = key == "albedo" or bool(
                getattr(item, "use_{:s}".format(key), True)
            )
            image = getattr(item, key, None) if enabled else None
            row = layout.row(align=True)
            if key != "albedo":
                row.prop(item, "use_{:s}".format(key), text="")
            target = row.row(align=True)
            target.enabled = enabled and image is not None
            op = target.operator(
                "mc_pbr.paint_channel",
                text="",
                icon="RADIOBUT_ON" if scene.mc_pbr_active_channel == key and enabled else "RADIOBUT_OFF",
            )
            op.channel = key
            row.label(text=channel["label"])
            row.label(text=image.name if image else "空")
            reset = row.row(align=True)
            reset.enabled = enabled and image is not None
            op = reset.operator("mc_pbr.reset_channel", text="", icon="BRUSH_DATA")
            op.channel = key

class MCPBR_PT_export(bpy.types.Panel):
    bl_idname = "MCPBR_PT_export"
    bl_label = "导出"
    bl_parent_id = "MCPBR_PT_sets"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MC PBR"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        layout.prop(scene, "mc_pbr_export_root")
        row = layout.row(align=True)
        row.operator("mc_pbr.export_active", text="导出当前", icon="EXPORT")
        row.operator("mc_pbr.export_all", text="导出全部", icon="FILE_TICK")
        layout.operator("mc_pbr.open_export_folder", text="打开导出目录", icon="FILEBROWSER")
        layout.operator("mc_pbr.refresh_preview", text="刷新预览", icon="FILE_REFRESH")

        if scene.mc_pbr_last_export:
            box = layout.box()
            lines = scene.mc_pbr_last_export.splitlines()
            for line in lines[:8]:
                box.label(text=line)
            if len(lines) > 8:
                box.label(text=f"... 还有 {len(lines) - 8} 个文件")
        if scene.mc_pbr_status:
            layout.label(text=scene.mc_pbr_status)


CLASSES = (
    MCPBR_OT_new_set,
    MCPBR_OT_duplicate_set,
    MCPBR_OT_rename_set,
    MCPBR_OT_delete_set,
    MCPBR_OT_paint_channel,
    MCPBR_OT_reset_channel,
    MCPBR_OT_export_active,
    MCPBR_OT_export_all,
    MCPBR_OT_register_current,
    MCPBR_OT_refresh_preview,
    MCPBR_OT_reset_preview_view,
    MCPBR_OT_open_export_folder,
    MCPBR_OT_new_block,
    MCPBR_OT_delete_block,
    MCPBR_OT_clear_face,
    MCPBR_PT_blocks,
    MCPBR_PT_sets,
    MCPBR_PT_active,
    MCPBR_PT_export,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
