"""Blender operators for texture sets, SQLite sync/publishing, channels, stage, and palettes."""
from __future__ import annotations

import traceback

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty

from .. import core
from ..domain import channels
from ..studio import stacks, stage
from . import palette

RESOLUTION_ITEMS = (
    ("16", "16 x 16", ""),
    ("32", "32 x 32", ""),
    ("64", "64 x 64", ""),
    ("128", "128 x 128", ""),
)


class MCPBR_OT_new_set(bpy.types.Operator):
    bl_idname = "mc_pbr.new_set"
    bl_label = "新建材质资产"
    bl_description = "在资产母库中新建一套内存绘制材质"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="材质名", default="new_material")
    resolution: EnumProperty(name="尺寸", items=RESOLUTION_ITEMS, default="16")

    def invoke(self, context, event):
        last = context.scene.mc_pbr_last_resolution
        if last in {"16", "32", "64", "128"}:
            self.resolution = last
        return context.window_manager.invoke_props_dialog(self, width=300)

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
    bl_description = "复制当前激活的材质资产"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return core.active_set(context.scene) is not None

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
    bl_description = "重命名当前材质并同步更新资产库与方块配对引用"
    bl_options = {"REGISTER", "UNDO"}

    new_name: StringProperty(name="新名称", default="")

    @classmethod
    def poll(cls, context):
        return core.active_set(context.scene) is not None

    def invoke(self, context, event):
        item = core.active_set(context.scene)
        if item is None:
            self.report({"WARNING"}, "没有激活的材质")
            return {"CANCELLED"}
        self.new_name = item.name
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        item = core.active_set(context.scene)
        if item is None:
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
    bl_label = "永久删除当前材质？"
    bl_description = "从资产母库删除该材质并解除引用它的方块面"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return len(context.scene.mc_pbr_sets) > 0

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        core.delete_set(context.scene)
        return {"FINISHED"}


class MCPBR_OT_save_library(bpy.types.Operator):
    bl_idname = "mc_pbr.save_library"
    bl_label = "保存草稿"
    bl_description = "将所有内存画布像素、方块配对草稿与已用色板立即写入 library.sqlite"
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
        self.report({"INFO"}, f"已保存 {count} 套材质至资产母库")
        return {"FINISHED"}


class MCPBR_OT_reload_library(bpy.types.Operator):
    bl_idname = "mc_pbr.reload_library"
    bl_label = "从磁盘重载资产库？（未保存的内存笔触将被覆盖）"
    bl_description = "从 library.sqlite 重新读取全部材质与色板到内存"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        scene = context.scene
        try:
            count = core.load_library(scene)
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "加载资产母库失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已从资产母库加载 {count} 套材质")
        return {"FINISHED"}


class MCPBR_OT_reload_roster(bpy.types.Operator):
    bl_idname = "mc_pbr.reload_roster"
    bl_label = "同步方块名单"
    bl_description = "从游戏资源库 materials.sqlite 同步最新注册方块列表"
    bl_options = {"REGISTER"}

    def execute(self, context):
        ok, msg = core.load_roster(context.scene)
        self.report({"INFO" if ok else "WARNING"}, msg)
        return {"FINISHED" if ok else "CANCELLED"}


class MCPBR_OT_publish_game_db(bpy.types.Operator):
    bl_idname = "mc_pbr.publish_game_db"
    bl_label = "发布到游戏"
    bl_description = "保存当前绘制结果，并将方块配对与引用的材质数据原子同步到 materials.sqlite"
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
    bl_description = "创建新材质并直接绑定到当前选中的游戏方块"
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
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        try:
            item = core.create_material_for_active_block(
                context.scene, self.name, int(self.resolution)
            )
            if item is None:
                self.report({"WARNING"}, "请先选择一个方块")
                return {"CANCELLED"}
            stage.frame_studio(context, stage.preview_cube(context.scene))
        except Exception:
            traceback.print_exc()
            self.report({"ERROR"}, "创建材质失败，查看系统控制台")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已创建并绑定材质 {item.name}")
        return {"FINISHED"}


class MCPBR_OT_bind_active_to_block(bpy.types.Operator):
    bl_idname = "mc_pbr.bind_active_to_block"
    bl_label = "绑定当前激活材质"
    bl_description = "将当前正在绘制的材质直接分配给选中的方块"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        scene = context.scene
        block = core.active_block(scene)
        active = core.active_set(scene)
        if block is None or active is None:
            return False
        if not bool(getattr(block, "translucent", False)) and core.set_has_opacity(active):
            return False
        return True

    def execute(self, context):
        if not core.block_all_from_active(context.scene):
            self.report({"WARNING"}, context.scene.mc_pbr_status or "无法绑定该材质")
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_focus_material(bpy.types.Operator):
    bl_idname = "mc_pbr.focus_material"
    bl_label = "切换绘制该材质"
    bl_description = "将该面绑定的材质设为当前绘制材质，并切入 Image Editor 画布"
    bl_options = {"REGISTER"}

    material_name: StringProperty(name="Material Name", default="")

    def execute(self, context):
        if not core.focus_set_by_name(
            context.scene, self.material_name, preview_target="BLOCK"
        ):
            self.report({"WARNING"}, f"未找到材质: {self.material_name}")
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_clear_block(bpy.types.Operator):
    bl_idname = "mc_pbr.clear_block"
    bl_label = "清空当前方块的材质配对？"
    bl_description = "解除该方块的材质绑定（不删除材质资产）"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        block = core.active_block(context.scene)
        return block is not None and core.is_block_bound(block)

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if not core.clear_block_bindings(context.scene):
            return {"CANCELLED"}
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
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_paint_channel(bpy.types.Operator):
    bl_idname = "mc_pbr.paint_channel"
    bl_label = "切换绘制通道"
    bl_description = "将 Image Editor 切换到该通道的内存画布进行绘制"
    bl_options = {"REGISTER"}

    channel: EnumProperty(name="Channel", items=channels.CHANNEL_ITEMS, default="albedo")

    @classmethod
    def description(cls, context, properties):
        key = getattr(properties, "channel", "albedo")
        tips = {
            "albedo": "切换至颜色画布（sRGB 基础色）",
            "opacity": "切换至半透明画布（255 不透明，1~254 半透明，0 全透明；仅游戏声明的半透明方块可绑定）",
            "normal": "切换至切线法线画布（平坦默认 #8080FF）",
            "height": "切换至有符号像素高度画布（128 零位，0 内凹 1/64，255 外凸 1/64）",
            "ao": "切换至环境光遮蔽画布（255 无遮蔽，0 全黑遮蔽）",
            "roughness": "切换至线性粗糙度画布（0 镜面光滑，128 中性，255 粗糙）",
            "metallic": "切换至金属度画布（0 非金属，255 金属）",
            "f0": "切换至电介质反射率画布（默认 10 ≈ 0.04）",
            "emissive": "切换至自发光强度画布（0 不发光，255 满发光）",
        }
        return tips.get(key, "切换至该通道画布")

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
        if not has_editor:
            self.report({"INFO"}, "请分屏打开一个 Image Editor 窗口进行像素绘制")
        return {"FINISHED"}


class MCPBR_OT_reset_channel(bpy.types.Operator):
    bl_idname = "mc_pbr.reset_channel"
    bl_label = "将该通道画布重置为默认值？"
    bl_description = "清空该通道已绘制内容，恢复为中性默认像素值"
    bl_options = {"REGISTER", "UNDO"}

    channel: EnumProperty(name="Channel", items=channels.CHANNEL_ITEMS, default="albedo")

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if not core.reset_channel(context.scene, self.channel):
            self.report({"WARNING"}, "通道未启用")
            return {"CANCELLED"}
        self.report({"INFO"}, f"已重置通道: {self.channel}")
        return {"FINISHED"}


class MCPBR_OT_bake_normal(bpy.types.Operator):
    bl_idname = "mc_pbr.bake_normal"
    bl_label = "从高度烘焙法线"
    bl_description = "将当前高度通道坡度烘焙写入法线通道并切换到 Normal Map 模式"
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
    bl_label = "聚焦预览视角"
    bl_description = "聚焦 3D 预览台对应模型视角，不打断当前绘制状态"

    target: EnumProperty(
        name="预览对象",
        items=(("block", "方块", ""),)
        + tuple((key, label, "") for key, label, _ in stacks.LAYOUTS),
        default="block",
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        return (
            core.active_block(context.scene) is not None
            or core.active_set(context.scene) is not None
        ) and stage.preview_area(context) is not None

    def execute(self, context):
        cube = stage.preview_cube(context.scene)
        sample = (
            stage.stack_object(context.scene, self.target)
            if self.target != "block"
            else None
        )
        if cube is None or (self.target != "block" and sample is None):
            cube = stage.ensure_studio(context.scene)
            core.apply_block_preview(context.scene)
            sample = stage.stack_object(context.scene, self.target)
        stage.frame_studio(context, cube, cube_only=True, sample=sample)
        return {"FINISHED"}


class MCPBR_OT_refresh_preview(bpy.types.Operator):
    bl_idname = "mc_pbr.refresh_preview"
    bl_label = "重建并刷新预览台"
    bl_description = "重新构建 3D 预览台集合、着色器节点与方块面材质分配"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if (
            core.active_set(context.scene) is not None
            or core.active_block(context.scene) is not None
        ):
            cube = stage.ensure_studio(context.scene)
            stage.frame_studio(context, cube)
        core.apply_active_set(context.scene)
        core.apply_channel(context.scene, set_editor=False)
        self.report({"INFO"}, "预览台已刷新")
        return {"FINISHED"}


class MCPBR_OT_pick_gray(bpy.types.Operator):
    bl_idname = "mc_pbr.pick_gray"
    bl_label = "选择 4 位灰度"
    bl_options = {"INTERNAL"}

    step: IntProperty(name="Gray Step", default=8, min=0, max=15)

    @classmethod
    def description(cls, context, properties):
        step = max(0, min(15, int(getattr(properties, "step", 8))))
        b = step * 17
        pct = b * 100.0 / 255.0
        ch = (
            core.active_channel_key(context.scene)
            if context and context.scene
            else "albedo"
        )
        extra = ""
        if ch == "height":
            delta = b - 128
            extra = f" · 高度偏移 {delta:+d} (±1/64 基准)"
        elif ch == "opacity":
            extra = f" · 不透明度 {pct:.1f}%"
        return f"4 位灰度 {step}/15 · 字节 {b} (#{b:02X}{b:02X}{b:02X} · {pct:.1f}%){extra}"

    def execute(self, context):
        b = max(0, min(15, int(self.step))) * 17
        non_color = core.active_channel_key(context.scene) != "albedo"
        if not palette.set_brush_rgb_u8(context, b, b, b, non_color=non_color):
            self.report({"WARNING"}, "未找到可用的图像绘制画笔")
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_pick_rgb_byte(bpy.types.Operator):
    bl_idname = "mc_pbr.pick_rgb_byte"
    bl_label = "选择通道默认色值"
    bl_description = "将画笔设为当前通道的精确默认/中性像素值"
    bl_options = {"INTERNAL"}

    r: IntProperty(default=128, min=0, max=255)
    g: IntProperty(default=128, min=0, max=255)
    b: IntProperty(default=128, min=0, max=255)
    non_color: BoolProperty(default=True)

    @classmethod
    def description(cls, context, properties):
        r = int(getattr(properties, "r", 128))
        g = int(getattr(properties, "g", 128))
        b = int(getattr(properties, "b", 128))
        return f"设为当前通道精确中性值 ({r}, {g}, {b} · #{r:02X}{g:02X}{b:02X})"

    def execute(self, context):
        if not palette.set_brush_rgb_u8(
            context, self.r, self.g, self.b, non_color=bool(self.non_color)
        ):
            self.report({"WARNING"}, "未找到可用的图像绘制画笔")
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_pick_used_color(bpy.types.Operator):
    bl_idname = "mc_pbr.pick_used_color"
    bl_label = "选择已用颜色"
    bl_options = {"INTERNAL"}

    hex_color: StringProperty(default="#808080")

    @classmethod
    def description(cls, context, properties):
        code = palette.normalize_hex(getattr(properties, "hex_color", "")) or "#808080"
        r, g, b = palette.hex_to_rgb_u8(code)
        return f"{code}  RGB({r}, {g}, {b})\n左键: 设为画笔颜色 · Shift+左键: 从色板移除"

    def invoke(self, context, event):
        if event and event.shift:
            palette.remove_used_hex(context.scene, self.hex_color, persist=True)
            palette.tag_paint_areas_redraw(context)
            return {"FINISHED"}
        return self.execute(context)

    def execute(self, context):
        r, g, b = palette.hex_to_rgb_u8(self.hex_color)
        if not palette.set_brush_rgb_u8(context, r, g, b, non_color=False):
            self.report({"WARNING"}, "未找到可用的图像绘制画笔")
            return {"CANCELLED"}
        return {"FINISHED"}


class MCPBR_OT_add_used_color(bpy.types.Operator):
    bl_idname = "mc_pbr.add_used_color"
    bl_label = "记录当前画笔颜色"
    bl_description = "将当前画笔颜色加入已用颜色色板并保存"
    bl_options = {"REGISTER"}

    def execute(self, context):
        rgb = palette.get_brush_rgb_u8(context, context.scene, non_color=False)
        if rgb is None:
            self.report({"WARNING"}, "未读取到当前画笔颜色")
            return {"CANCELLED"}
        added = palette.add_used_rgb(context.scene, rgb[0], rgb[1], rgb[2], persist=True)
        code = palette.rgb_u8_to_hex(*rgb)
        if not added:
            self.report({"INFO"}, f"色板中已存在 {code}")
        return {"FINISHED"}


class MCPBR_OT_extract_texture_colors(bpy.types.Operator):
    bl_idname = "mc_pbr.extract_texture_colors"
    bl_label = "提取当前材质颜色"
    bl_description = "从当前激活材质的 Color 画布中提取已有像素颜色加入色板"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        item = core.active_set(context.scene)
        return item is not None and item.albedo is not None

    def execute(self, context):
        added = palette.extract_colors_from_active_set(context.scene)
        self.report({"INFO"}, f"已从当前材质新增 {added} 种颜色到色板")
        return {"FINISHED"}


class MCPBR_OT_clear_used_colors(bpy.types.Operator):
    bl_idname = "mc_pbr.clear_used_colors"
    bl_label = "清空已用颜色色板？"
    bl_description = "清空全部已记录的历史颜色（Shift+点击单个色块可单独移除）"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return len(context.scene.mc_pbr_used_colors) > 0

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        palette.clear_used_colors(context.scene, persist=True)
        return {"FINISHED"}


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
    MCPBR_OT_bind_active_to_block,
    MCPBR_OT_focus_material,
    MCPBR_OT_clear_block,
    MCPBR_OT_clear_face,
    MCPBR_OT_paint_channel,
    MCPBR_OT_reset_channel,
    MCPBR_OT_bake_normal,
    MCPBR_OT_refresh_preview,
    MCPBR_OT_reset_preview_view,
    MCPBR_OT_pick_gray,
    MCPBR_OT_pick_rgb_byte,
    MCPBR_OT_pick_used_color,
    MCPBR_OT_add_used_color,
    MCPBR_OT_extract_texture_colors,
    MCPBR_OT_clear_used_colors,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
