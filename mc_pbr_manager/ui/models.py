"""Small contextual tools in the native 3D View. The scene itself is the workspace."""
import sqlite3
from pathlib import Path

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, IntVectorProperty,
                       PointerProperty, StringProperty)

from ..domain import models, records
from ..studio import assets, mesh_uv, preview
from . import panels

BOXES = (('COLLISION', '碰撞', '阻挡移动'), ('SELECTION', '选取', '准星射线'),
         ('HIT', '攻击', '实体草稿'), ('HURT', '受击', '实体草稿'), ('TRIGGER', '触发', '实体草稿'))
ROLES = (('NONE', '场景对象', ''), ('ROOT', '模型定义', ''), ('PART', '部件', ''),
         ('INSTANCE', '场景实例', ''), ('RIG', '骨架', ''), ('LIGHT', '绑定点光源', ''),
         ('CELLS', '占格轮廓', ''), *BOXES)


def _guide(self, context):
    assets.update_guide(self.id_data)


def _preview(self, context):
    if self.role == 'PART' and context.scene:
        assets.apply_slot(context.scene, self.id_data)


def _visibility(self, context):
    if self.role == 'ROOT':
        for obj in assets.members(self.id_data):
            role = obj.mc_model.role
            if role in assets.BOX_ROLES:
                # Excluding a box from the dependency graph loses its parent transform on reload.
                if obj.name in context.view_layer.objects:
                    obj.hide_set(not self.show_boxes or (role == 'SELECTION' and self.follow_collision))
    elif self.role == 'LIGHT':
        self.id_data.hide_render = self.id_data.hide_viewport = not self.enabled


class MCModelObject(bpy.types.PropertyGroup):
    role: EnumProperty(items=ROLES, default='NONE')
    order: IntProperty(default=65535)
    owner: PointerProperty(type=bpy.types.Object)
    source: PointerProperty(type=bpy.types.Collection)
    guide: PointerProperty(type=bpy.types.Object)
    key: StringProperty(name='模型 ID')
    kind: EnumProperty(name='类型', items=(
        ('CUBE', '默认立方体', '完整一格，六面投影与地形合并'),
        ('MESH', '网格 + UV', '使用活动 UV 和 Blender 材质槽，节点原点用于程序旋转'),
        ('ENTITY', '生物实体', '骨架及动作保存在 .blend 中'),
    ), default='MESH')
    shift: FloatVectorProperty(name='偏移 XYZ', size=3, min=-16., max=16.,
                               description='旋转后的平移，游戏坐标，每单位为 1/16 格')
    tilt: FloatProperty(name='倾角', subtype='ANGLE', min=-1.5707964, max=1.5707964,
                        description='绕格心的游戏 X 轴旋转，北墙为基准')
    light_id: StringProperty(name='光源 ID')
    cells: IntVectorProperty(name='占格 XYZ', size=3, min=1, max=15, default=(1, 1, 1), update=_guide,
                             description='游戏坐标，Y 为高度。与碰撞、选取框相互独立')
    show_cells: BoolProperty(name='占格轮廓', default=True, update=_guide)
    preview_open: BoolProperty(name='预览开门', default=False)
    show_boxes: BoolProperty(name='显示框', default=True, update=_visibility)
    follow_collision: BoolProperty(name='选取沿用碰撞', default=True, update=_visibility)
    part_id: StringProperty(name='节点 ID')
    preview: BoolProperty(name='使用游戏六面材质预览', update=_preview,
                          description='替换此部件的材质槽，保留其余场景对象')
    enabled: BoolProperty(name='启用绑定灯', default=True, update=_visibility)


class MCModelState(bpy.types.PropertyGroup):
    name: StringProperty()
    mode: StringProperty()


def load_states(scene):
    scene.mc_model_states.clear()
    try:
        states = models.roster(records.game_db_abs(scene))
    except (ValueError, sqlite3.Error):
        return
    for key, mode in states.items():
        if mode != 'procedural':
            entry = scene.mc_model_states.add()
            entry.name, entry.mode = key, mode


def _owner(scene, root):
    target = scene.mc_model_target or root
    if assets.root_of(target) != root or target.mc_model.role not in ('ROOT', 'PART', 'RIG'):
        raise ValueError('请选择当前定义的根、部件或骨架作为绑定目标')
    bone = scene.mc_model_bone if target.type == 'ARMATURE' else ''
    if bone and bone not in target.data.bones:
        raise ValueError('指定的骨骼不存在')
    return target, bone


def _change_root(scene, context):
    scene.mc_model_target = None
    scene.mc_model_bone = ''


def _action(context, action):
    scene, obj = context.scene, context.active_object
    root = scene.mc_model_root
    key = scene.mc_model_key.strip()
    if action in ('IMPORT', 'CUBE', 'SLAB', 'TORCH', 'EMPTY', 'ENTITY'):
        assets.from_template(context, key, action)
        return '已在 3D 游标处添加模型定义'
    if action == 'READ_DRAFT':
        library = models.read(_draft_path(scene))
        if len(library) != 1:
            raise ValueError('请指定单个模型草稿')
        assets.import_model(context, *next(iter(library.items())))
        return '已读入草稿'
    if action == 'SYNC':
        from ..domain import blocks
        ok, message = blocks.load_roster(scene)
        if not ok or not scene.mc_model_states:
            raise ValueError('请先运行新版 minecraft roster，并指定游戏库')
        return f'已同步 {len(scene.mc_model_states)} 个可编辑方块'
    if not root or root.name not in scene.objects or root.mc_model.role != 'ROOT':
        raise ValueError('请先选择或创建模型定义')
    if action == 'FOCUS':
        assets.activate(context, root)
    elif action == 'SNAP':
        assets.snap_box(context, root, obj)
    elif action in ('NORTH', 'EAST', 'SOUTH', 'WEST'):
        assets.instantiate(context, root, placement=('NORTH', 'EAST', 'SOUTH', 'WEST').index(action))
    elif action in ('PLACE', 'SWITCH'):
        if action == 'SWITCH' and (not obj or obj.mc_model.role != 'INSTANCE'):
            raise ValueError('请选择要切换的实例')
        assets.instantiate(context, root, instance=obj if action == 'SWITCH' else None)
    elif action == 'CLONE':
        assets.import_model(context, key, assets.export_model(context, root))
    elif action == 'DETACH':
        if not obj:
            raise ValueError('请选择要解除绑定的对象')
        assets.detach(scene, obj)
    elif action in ('PART', 'LIGHT', 'RIG', 'AS_BOX', 'BOX', 'NEW_LIGHT'):
        owner, bone = _owner(scene, root)
        if action == 'BOX':
            if not scene.mc_model_target and obj and obj.mc_model.role == 'PART' and assets.root_of(obj) == root:
                owner = obj
            box = assets.add_box(context, root, owner, scene.mc_model_box, bone)
            root.mc_model.show_boxes = True
            assets.activate(context, box)
        elif action == 'NEW_LIGHT':
            assets.activate(context, assets.add_light(root, owner, scene.cursor.location, bone=bone))
        else:
            if not obj:
                raise ValueError('请选择要绑定的对象')
            role = scene.mc_model_box if action == 'AS_BOX' else action
            assets.attach(scene, root, obj, owner, role, bone)
    elif action in ('CHECK', 'DRAFT', 'PUBLISH', 'PUBLISH_ALL'):
        targets = assets.roots(scene) if action == 'PUBLISH_ALL' else [root]
        changes = {}
        for target in targets:
            state = target.mc_model.key
            if state in changes:
                raise ValueError(f'存在重复定义 {state}，布景请使用实例')
            changes[state] = assets.export_model(context, target)
        if action == 'CHECK':
            model = changes[root.mc_model.key]
            registered = scene.mc_model_states.get(root.mc_model.key)
            if registered:
                models.validate_game_model(root.mc_model.key, model, registered.mode)
            selection = '沿用碰撞' if model.selection is None else str(len(model.selection))
            triangles = sum(len(part.triangles) for part in model.nodes)
            return (f'占格 {model.cells}，{model.kind} · 节点 {len(model.nodes)}，UV 三角形 {triangles}，'
                    f'碰撞 {len(model.collision)}，选取 {selection}，灯 {len(model.lights)}')
        if action == 'DRAFT':
            models.write(_draft_path(scene), changes)
            return '已导出独立模型草稿'
        states = models.roster(records.game_db_abs(scene))
        if action == 'PUBLISH' and sum(o.mc_model.key in changes for o in assets.roots(scene)) > 1:
            raise ValueError('同一模型存在多个定义，请修正 ID 或改用实例')
        from ..domain import texture_sets

        def publish_uv():
            texture_sets.publish_mesh_materials(scene, models.material_names(changes))
        count = models.publish(assets.model_path(scene), changes, states, publish_materials=publish_uv)
        return f'已发布 {count} 个模型定义，重启游戏后生效'
    else:
        raise ValueError('未知的模型操作')
    return '已更新模型'


def _draft_path(scene):
    path = Path(records.resolve_path(scene.mc_model_draft, ('draft.mcmodel',)))
    if path.suffix != '.mcmodel' or path.resolve() == assets.model_path(scene).resolve():
        raise ValueError('草稿须另存为独立的 .mcmodel 文件')
    return path


class MCPBR_OT_assign_uv(bpy.types.Operator):
    bl_idname = 'mc_pbr.assign_uv'
    bl_label = '分配当前 PBR 材质'
    bl_description = '网格编辑模式只分配给所选面，物体模式分配给整个部件'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            mesh_uv.assign(context)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class MCPBR_OT_model(bpy.types.Operator):
    bl_idname = 'mc_pbr.model'
    bl_label = 'MC 模型编辑'
    bl_options = {'REGISTER', 'UNDO'}
    action: StringProperty()

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        try:
            message = _action(context, self.action)
        except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, message)
        return {'FINISHED'}


def _button(layout, action, label, icon='NONE'):
    layout.operator('mc_pbr.model', text=label, icon=icon).action = action


class MCModelPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'MC PBR'


class MCPBR_PT_assets(MCModelPanel, bpy.types.Panel):
    bl_label = '模型与布景'

    def draw(self, context):
        layout, scene = self.layout, context.scene
        layout.prop(scene, 'mc_pbr_game_db', text='游戏库')
        layout.prop(scene, 'mc_model_path', text='模型库', placeholder='游戏库同级的 ../models/blocks.mcmodel')
        row = layout.row(align=True)
        row.prop_search(scene, 'mc_model_key', scene, 'mc_model_states', text='方块')
        _button(row, 'SYNC', '', 'FILE_REFRESH')
        layout.prop(scene, 'mc_model_key', text='自填 ID')
        _button(layout, 'IMPORT', '从游戏库载入模型', 'IMPORT')
        row = layout.row(align=True)
        for action, label in [('CUBE', '整块'), ('SLAB', '半砖'), ('TORCH', '火把'), ('EMPTY', '网格'), ('ENTITY', '实体')]:
            _button(row, action, label)
        layout.separator()
        layout.prop(scene, 'mc_model_root', text='定义')
        root = scene.mc_model_root
        if not root:
            return
        row = layout.row(align=True)
        _button(row, 'FOCUS', '选中源')
        _button(row, 'PLACE', '放置实例', 'DUPLICATE')
        if context.object and context.object.mc_model.role == 'INSTANCE':
            _button(row, 'SWITCH', '切换实例')
        _button(layout, 'CLONE', '复制为上方 ID')
        layout.prop(root.mc_model, 'key')
        layout.prop(root.mc_model, 'kind', expand=True)
        if root.mc_model.kind == 'ENTITY':
            layout.label(text='骨架、动作和实体框保存在 .blend 中')
        if root.mc_model.kind == 'MESH' and root.mc_model.key in ('torch', 'stone_slab', 'furnace', 'door', 'bench'):
            panel = layout.box()
            panel.label(text='放置预览 · 在游标处添加实例')
            if root.mc_model.key == 'door':
                panel.prop(root.mc_model, 'preview_open')
                panel.label(text='铰链轴取自 panel 物体原点')
            if root.mc_model.key in ('torch', 'stone_slab'):
                panel.prop(root.mc_model, 'shift', text='偏移 (1/16)')
                panel.prop(root.mc_model, 'tilt')
            row = panel.row(align=True)
            if root.mc_model.key != 'stone_slab':
                for direction, label in zip(('NORTH', 'EAST', 'SOUTH', 'WEST'), '北东南西'):
                    _button(row, direction, label + ('墙' if root.mc_model.key == 'torch' else '向'))
            else:
                _button(row, 'NORTH', '上半砖')
        layout.label(text='游戏 XYZ · Y 向上 · 1 格 = 2 BU')
        layout.prop(root.mc_model, 'cells', text='占格')
        row = layout.row(align=True)
        row.prop(root.mc_model, 'show_cells')
        row.prop(root.mc_model, 'show_boxes')


class MCPBR_PT_bind(MCModelPanel, bpy.types.Panel):
    bl_label = '部件、框与点光源'

    @classmethod
    def poll(cls, context):
        return context.scene.mc_model_root is not None

    def draw(self, context):
        layout, scene, obj = self.layout, context.scene, context.object
        root = scene.mc_model_root
        layout.prop(scene, 'mc_model_target', text='绑定目标', placeholder='默认绑定模型根')
        target = scene.mc_model_target
        if target and target.type == 'ARMATURE':
            layout.prop_search(scene, 'mc_model_bone', target.data, 'bones', text='骨骼')
        row = layout.row(align=True)
        _button(row, 'PART', '绑定网格', 'MESH_CUBE')
        _button(row, 'RIG', '绑定骨架')
        _button(row, 'DETACH', '解绑')
        layout.prop(root.mc_model, 'follow_collision')
        layout.prop(scene, 'mc_model_box', text='框类型')
        row = layout.row(align=True)
        _button(row, 'BOX', '生成框', 'CUBE')
        _button(row, 'AS_BOX', '指定所选网格为框')
        row = layout.row(align=True)
        _button(row, 'NEW_LIGHT', '游标处加灯', 'LIGHT_POINT')
        _button(row, 'LIGHT', '绑定选中点光源')
        if not obj or obj.mc_model.role in ('NONE', 'INSTANCE', 'ROOT'):
            return
        meta = obj.mc_model
        box = layout.box()
        box.label(text=obj.name + (' → ' + meta.owner.name if meta.owner else ''))
        if meta.role == 'PART':
            if root.mc_model.kind == 'CUBE':
                box.prop(meta, 'preview')
                _button(box, 'SNAP', '吸附到 1/16 格并刷新投影')
            else:
                box.prop(meta, 'part_id')
                box.label(text='使用活动 UV 层和原生材质槽')
                box.template_list('MCPBR_UL_sets', 'uv_sets', scene, 'mc_pbr_sets',
                                  scene, 'mc_pbr_active_index', rows=3)
                box.operator('mc_pbr.new_set', text='新建 PBR 材质', icon='ADD')
                box.operator('mc_pbr.assign_uv', text='分配给所选面' if context.mode == 'EDIT_MESH' else '分配给整个部件')
        elif meta.role == 'LIGHT' and obj.type == 'LIGHT' and obj.data.type == 'POINT':
            box.prop(meta, 'light_id')
            box.prop(meta, 'enabled')
            for prop in ('color', 'energy', 'shadow_soft_size', 'use_custom_distance', 'cutoff_distance', 'use_shadow'):
                box.prop(obj.data, prop)
            box.label(text=f'游戏强度 {obj.data.energy / assets.WATTS:.3g} · 范围 {obj.data.cutoff_distance / assets.UNIT:.3g} 格')
        elif meta.role in assets.BOX_ROLES:
            box.prop(obj, 'location')
            box.prop(obj, 'dimensions')
            _button(box, 'SNAP', '吸附到 1/16 格')


class MCPBR_PT_publish(MCModelPanel, bpy.types.Panel):
    bl_label = '模型发布'

    def draw(self, context):
        layout = self.layout
        _button(layout, 'CHECK', '检查当前定义', 'CHECKMARK')
        row = layout.row(align=True)
        _button(row, 'PUBLISH', '发布当前定义')
        _button(row, 'PUBLISH_ALL', '发布场景定义')
        layout.prop(context.scene, 'mc_model_draft', text='单模型草稿')
        row = layout.row(align=True)
        _button(row, 'DRAFT', '导出草稿')
        _button(row, 'READ_DRAFT', '导入草稿')


class MCPBR_PT_scene_materials(MCModelPanel, bpy.types.Panel):
    bl_label = '方块材质与绘制'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        panels.draw_db_settings_box(layout, context.scene)
        panels.draw_blocks_section(layout, context, list_id='scene_blocks')
        panels.draw_sets_section(layout, context, list_id='scene_sets')
        panels.draw_channels_and_palettes(layout, context)
        layout.operator('mc_pbr.publish_game_db', text='发布材质')


_last_active = None


def follow_active():
    global _last_active
    context = bpy.context
    scene = context.scene
    obj = context.active_object
    if not scene or not obj:
        _last_active = None
        return
    if obj.mc_model.role == 'ROOT' and obj.mc_model.source:
        collection = obj.mc_model.source
        if collection.instance_offset != obj.matrix_world.translation:
            collection.instance_offset = obj.matrix_world.translation
    identity = (scene.as_pointer(), obj.as_pointer(), obj.active_material_index)
    if identity == _last_active:
        return
    _last_active = identity
    root = assets.root_of(obj)
    if root and root != scene.mc_model_root:
        scene.mc_model_root = root
    if obj.mc_model.role != 'PART':
        return
    if root and root.mc_model.kind == 'CUBE':
        index = scene.mc_pbr_blocks.find(root.mc_model.key)
        if index >= 0 and index != scene.mc_pbr_active_block_index:
            scene.mc_pbr_active_block_index = index
    if obj.active_material:
        for item in scene.mc_pbr_sets:
            if item.material == obj.active_material and records.active_set(scene) != item:
                preview.focus_set_by_name(scene, item.name)
                break


CLASSES = (MCModelObject, MCModelState, MCPBR_OT_model, MCPBR_OT_assign_uv, MCPBR_PT_assets, MCPBR_PT_bind,
           MCPBR_PT_publish, MCPBR_PT_scene_materials)


def _is_root(scene, obj):
    return obj.mc_model.role == 'ROOT' and obj.name in scene.objects


def _is_owner(scene, obj):
    return obj.mc_model.role in ('ROOT', 'PART', 'RIG') and assets.root_of(obj) == scene.mc_model_root


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.mc_model = PointerProperty(type=MCModelObject)
    scene = bpy.types.Scene
    scene.mc_model_root = PointerProperty(type=bpy.types.Object, poll=_is_root, update=_change_root)
    scene.mc_model_target = PointerProperty(type=bpy.types.Object, poll=_is_owner)
    scene.mc_model_bone = StringProperty()
    scene.mc_model_path = StringProperty(subtype='FILE_PATH', options={'PATH_SUPPORTS_BLEND_RELATIVE'})
    scene.mc_model_draft = StringProperty(subtype='FILE_PATH', default='//draft.mcmodel',
                                          options={'PATH_SUPPORTS_BLEND_RELATIVE'})
    scene.mc_model_key = StringProperty(default='stone')
    scene.mc_model_states = CollectionProperty(type=MCModelState)
    scene.mc_model_box = EnumProperty(items=BOXES)


def unregister():
    global _last_active
    _last_active = None
    for name in ('root', 'target', 'bone', 'path', 'draft', 'key', 'states', 'box'):
        delattr(bpy.types.Scene, 'mc_model_' + name)
    del bpy.types.Object.mc_model
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
