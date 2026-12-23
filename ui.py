"""Sidebar UI and operators for the dual-SQLite MC PBR workflow."""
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
    bl_label = "新建材质资产"
    bl_description = "在 SQLite 资产母库中新建一套内存绘制材质；可随时分配给游戏名单中的方块"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="材质名", default="new_material")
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
            self.report({"ERROR"}, "创建材质失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已创建材质 {item.name}")
        return {"FINISHED"}


class MCPBR_OT_duplicate_set(bpy.types.Operator):
    bl_idname = "mc_pbr.duplicate_set"
    bl_label = "复制材质"
    bl_description = "在 SQLite 资产母库中复制当前激活材质"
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
    bl_description = "重命名当前材质并同步更新资产母库与方块配对引用"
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
    bl_label = "从资产母库永久删除当前材质？"
    bl_description = "从 library.sqlite 中删除该材质并解除引用它的方块面"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        if len(context.scene.mc_pbr_sets) == 0:
            self.report({"WARNING"}, "资产库中没有材质")
            return {"CANCELLED"}
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        core.delete_set(context.scene)
        return {"FINISHED"}


class MCPBR_OT_save_library(bpy.types.Operator):
    bl_idname = "mc_pbr.save_library"
    bl_label = "保存资产母库"
    bl_description = "将所有内存画布的当前像素立即写入 library.sqlite（不修改游戏资源库）"
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        try:
            count = core.save_library(scene)
            core.save_draft_roster(scene)
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "写入资产母库失败，查看系统控制台")
            return {"CANCELLED"}
        msg = f"已保存 {count} 套材质至资产母库 ({core.library_db_abs(scene)})"
        scene.mc_pbr_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MCPBR_OT_reload_library(bpy.types.Operator):
    bl_idname = "mc_pbr.reload_library"
    bl_label = "重载资产母库"
    bl_description = "从 library.sqlite 重新读取全部材质到内存画布"
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        try:
            count = core.load_library(scene)
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "加载资产母库失败，查看系统控制台")
            return {"CANCELLED"}
        msg = f"已从资产母库加载 {count} 套材质"
        scene.mc_pbr_status = msg
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MCPBR_OT_reload_roster(bpy.types.Operator):
    bl_idname = "mc_pbr.reload_roster"
    bl_label = "同步方块名单"
    bl_description = "从游戏资源库 materials.sqlite 读取最新注册方块列表（获取 minecraft roster 新增的方块）"
    bl_options = {"REGISTER"}

    def execute(self, context):
        ok, msg = core.load_roster(context.scene)
        self.report({"INFO" if ok else "WARNING"}, msg)
        return {"FINISHED" if ok else "CANCELLED"}


class MCPBR_OT_publish_game_db(bpy.types.Operator):
    bl_idname = "mc_pbr.publish_game_db"
    bl_label = "发布到游戏资源库"
    bl_description = "保存当前绘制结果，并将方块配对与实际引用的材质二进制数据原子同步到 materials.sqlite"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            ok, msg = core.publish_game_db(context.scene)
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "发布到游戏资源库失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO" if ok else "WARNING"}, msg)
        return {"FINISHED" if ok else "CANCELLED"}


class MCPBR_OT_material_for_block(bpy.types.Operator):
    bl_idname = "mc_pbr.material_for_block"
    bl_label = "为选中方块新建材质"
    bl_description = "在资产母库中创建一套新材质并直接绑定到当前选中的游戏方块"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="材质名", default="")
    resolution: EnumProperty(name="尺寸", items=RESOLUTION_ITEMS, default="16")

    @classmethod
    def poll(cls, context):
        return core.active_block(context.scene) is not None

    def invoke(self, context, event):
        block = core.active_block(context.scene)
        bid = core.block_id_of(block)
        self.name = bid or "new_material"
        if block is not None and str(block.resolution) in {"16", "32", "64", "128"}:
            self.resolution = str(block.resolution)
        else:
            last = context.scene.mc_pbr_last_resolution
            if last in {"16", "32", "64", "128"}:
                self.resolution = last
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        try:
            item = core.create_material_for_active_block(
                context.scene, self.name, int(self.resolution)
            )
            if item is None:
                self.report({"WARNING"}, "请先从名单中选择一个方块")
                return {"CANCELLED"}
            studio.frame_studio(context, studio.preview_cube(context.scene))
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "创建材质失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已创建并绑定材质 {item.name}")
        return {"FINISHED"}


class MCPBR_OT_clear_block(bpy.types.Operator):
    bl_idname = "mc_pbr.clear_block"
    bl_label = "清空当前方块的材质配对？"
    bl_description = "解除该方块的材质绑定（不会删除游戏方块名单，也不会删除资产母库中的材质）"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        block = core.active_block(context.scene)
        return block is not None and core.is_block_bound(block)

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if not core.clear_block_bindings(context.scene):
            self.report({"WARNING"}, "没有激活的方块")
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_paint_channel(bpy.types.Operator):
    bl_idname = "mc_pbr.paint_channel"
    bl_label = "切换绘制通道"
    bl_description = "点击左侧圆点，把 Image Editor 切到这个通道的内存画布"
    bl_options = {"REGISTER"}

    channel: EnumProperty(name="Channel", items=channels.CHANNEL_ITEMS, default="albedo")

    def execute(self, context):
        item = core.active_set(context.scene)
        if item is None:
            self.report({"WARNING"}, "没有激活的材质")
            return {"CANCELLED"}
        enabled = self.channel == "albedo" or bool(
            getattr(item, f"use_{self.channel}", True)
        )
        if not enabled or getattr(item, self.channel, None) is None:
            self.report({"WARNING"}, "该通道未启用")
            return {"CANCELLED"}
        has_editor = core.paint_channel(context.scene, self.channel)
        if has_editor:
            self.report({"INFO"}, f"当前绘制通道: {self.channel}")
        else:
            self.report({"INFO"}, "请打开一个 Image Editor 窗口进行绘制")
        return {"FINISHED"}


class MCPBR_OT_reset_channel(bpy.types.Operator):
    bl_idname = "mc_pbr.reset_channel"
    bl_label = "重置为默认值"
    bl_description = "将该通道重置为中性默认像素值并保存至资产母库"
    bl_options = {"REGISTER", "UNDO"}

    channel: EnumProperty(name="Channel", items=channels.CHANNEL_ITEMS, default="albedo")

    def execute(self, context):
        if not core.reset_channel(context.scene, self.channel):
            self.report({"WARNING"}, "通道未启用")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已重置通道 {self.channel}")
        return {"FINISHED"}


class MCPBR_OT_bake_normal(bpy.types.Operator):
    bl_idname = "mc_pbr.bake_normal"
    bl_label = "从高度烘焙法线"
    bl_description = "将当前高度通道的坡度写入法线通道并切换到 Normal Map 模式"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        item = core.active_set(context.scene)
        return item is not None and bool(item.use_height)

    def execute(self, context):
        if not core.bake_normal_from_height(context.scene):
            self.report({"WARNING"}, "无法烘焙法线")
            return {"CANCELLED"}
        self.report({"INFO"}, "已从高度烘焙法线")
        return {"FINISHED"}


class MCPBR_OT_reset_preview_view(bpy.types.Operator):
    bl_idname = "mc_pbr.reset_preview_view"
    bl_label = "复位到当前方块"
    bl_description = "恢复当前方块的三面预览视角，不退出绘制或切换贴图"

    target: EnumProperty(
        name="预览对象",
        items=(("block", "当前方块", ""),) + tuple((key, label, "") for key, label, _ in stacks.LAYOUTS),
        default="block",
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        return (
            core.active_block(context.scene) is not None or core.active_set(context.scene) is not None
        ) and studio.preview_area(context) is not None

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
    bl_label = "刷新预览台"
    bl_description = "重新构建并应用当前材质与预览台方块面分配"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if core.active_set(context.scene) is not None:
            cube = studio.ensure_studio(context.scene)
            studio.frame_studio(context, cube)
        core.apply_active_set(context.scene)
        core.apply_channel(context.scene, set_editor=False)
        self.report({"INFO"}, "预览已刷新")
        return {"FINISHED"}


class MCPBR_OT_clear_face(bpy.types.Operator):
    bl_idname = "mc_pbr.clear_face"
    bl_label = "清空该面材质"
    bl_description = "清空这个面的材质绑定（在游戏中显示回退纯色）"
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
    bl_label = "MC PBR 游戏方块名单与发布"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MC PBR"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        game_box = layout.box()
        game_box.prop(scene, "mc_pbr_game_db", text="游戏库")
        row = game_box.row(align=True)
        row.operator("mc_pbr.reload_roster", text="同步名单", icon="FILE_REFRESH")
        row.operator("mc_pbr.publish_game_db", text="发布到游戏库", icon="EXPORT")

        total = len(scene.mc_pbr_blocks)
        if total == 0:
            layout.label(text="未加载方块名单，请检查游戏库路径或运行 minecraft roster", icon="ERROR")
            if scene.mc_pbr_status:
                layout.label(text=scene.mc_pbr_status)
            return

        bound_count = sum(1 for b in scene.mc_pbr_blocks if core.is_block_bound(b))
        header = layout.row(align=True)
        header.label(text=f"已配对 {bound_count} / {total}")
        header.prop(scene, "mc_pbr_block_filter", expand=True)

        row = layout.row()
        row.template_list(
            "MCPBR_UL_blocks",
            "",
            scene,
            "mc_pbr_blocks",
            scene,
            "mc_pbr_active_block_index",
            rows=6,
        )
        col = row.column(align=True)
        col.operator("mc_pbr.material_for_block", text="", icon="ADD")
        col.operator("mc_pbr.clear_block", text="", icon="X")

        block = core.active_block(scene)
        if block is None:
            return

        bid = core.block_id_of(block)
        info_row = layout.row(align=True)
        info_row.label(text=f"方块 ID: {bid}", icon="LOCKED")
        info_row.label(
            text=f"{block.resolution}px" if block.resolution else "未配对",
            icon="INFO",
        )

        layout.operator("mc_pbr.reset_preview_view", icon="VIEWZOOM").target = "block"
        row = layout.row(align=True)
        for key, label, _ in stacks.LAYOUTS:
            row.operator("mc_pbr.reset_preview_view", text=label).target = key
        layout.prop(scene, "mc_pbr_relief")
        layout.prop(block, "show_faces", text="六个面独立材质")

        if block.show_faces:
            for face in channels.FACE_SLOTS:
                row = layout.row(align=True)
                row.prop_search(
                    block,
                    f"{face}_set",
                    scene,
                    "mc_pbr_sets",
                    text=channels.FACE_LABELS[face],
                )
                op = row.operator("mc_pbr.clear_face", text="", icon="X")
                op.face = face
        else:
            row = layout.row(align=True)
            row.prop_search(block, "all_set", scene, "mc_pbr_sets", text="材质")
            row.operator("mc_pbr.clear_block", text="", icon="X")

        if scene.mc_pbr_status:
            layout.label(text=scene.mc_pbr_status, icon="INFO")


class MCPBR_PT_sets(bpy.types.Panel):
    bl_idname = "MCPBR_PT_sets"
    bl_label = "MC PBR 材质资产母库 (SQLite)"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MC PBR"
    bl_order = 1

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        lib_box = layout.box()
        lib_box.prop(scene, "mc_pbr_library_db", text="资产库")
        row = lib_box.row(align=True)
        row.operator("mc_pbr.save_library", text="保存资产库", icon="FILE_TICK")
        row.operator("mc_pbr.reload_library", text="重载资产库", icon="FILE_REFRESH")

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

        layout.operator("mc_pbr.refresh_preview", text="刷新预览台", icon="SCENE_DATA")


class MCPBR_PT_active(bpy.types.Panel):
    bl_idname = "MCPBR_PT_active"
    bl_label = "当前材质通道绘制"
    bl_parent_id = "MCPBR_PT_sets"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MC PBR"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        item = core.active_set(scene)
        if item is None:
            layout.label(text="请先在资产库新建或选择一个材质", icon="INFO")
            return

        preview = layout.box()
        preview.label(text="法线预览", icon="NORMALS_FACE")
        preview.prop(item, "normal_mode", text="模式")
        preview.prop(item, "normal_strength", text="强度")
        if item.use_height:
            preview.operator("mc_pbr.bake_normal", icon="RENDER_RESULT")

        row = layout.row(align=True)
        row.label(text=f"{item.name}   {item.resolution}x{item.resolution}", icon="IMAGE_DATA")
        row.operator("mc_pbr.rename_set", text="重命名", icon="OUTLINER_DATA_FONT")

        layout.label(text="内存绘制通道（保存/发布时写入 SQLite）")
        for channel in channels.CHANNELS:
            key = channel["key"]
            enabled = key == "albedo" or bool(getattr(item, f"use_{key}", True))
            image = getattr(item, key, None) if enabled else None
            row = layout.row(align=True)
            if key != "albedo":
                row.prop(item, f"use_{key}", text="")
            target = row.row(align=True)
            target.enabled = enabled and image is not None
            op = target.operator(
                "mc_pbr.paint_channel",
                text="",
                icon="RADIOBUT_ON" if scene.mc_pbr_active_channel == key and enabled else "RADIOBUT_OFF",
            )
            op.channel = key
            row.label(text=channel["label"])
            row.label(text=image.name if image else "未启用")
            reset = row.row(align=True)
            reset.enabled = enabled and image is not None
            op = reset.operator("mc_pbr.reset_channel", text="", icon="BRUSH_DATA")
            op.channel = key


CLASSES = (
    MCPBR_OT_new_set,
    MCPBR_OT_duplicate_set,
    MCPBR_OT_rename_set,
    MCPBR_OT_delete_set,
    MCPBR_OT_save_library,
    MCPBR_OT_reload_library,
    MCPBR_OT_reload_roster,
    MCPBR_OT_publish_game_db,
    MCPBR_OT_material_for_block,
    MCPBR_OT_clear_block,
    MCPBR_OT_paint_channel,
    MCPBR_OT_reset_channel,
    MCPBR_OT_bake_normal,
    MCPBR_OT_refresh_preview,
    MCPBR_OT_reset_preview_view,
    MCPBR_OT_clear_face,
    MCPBR_PT_blocks,
    MCPBR_PT_sets,
    MCPBR_PT_active,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
