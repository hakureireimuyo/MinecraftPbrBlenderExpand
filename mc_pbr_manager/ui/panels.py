"""Modular UI layout builders for the standalone MC PBR Workbench panels."""
from __future__ import annotations

from .. import core
from ..domain import channels
from ..studio import stacks
from . import palette

SHORT_FACE_LABELS = {
    "top": "顶 (+Z)",
    "bottom": "底 (-Z)",
    "front": "前 (-Y)",
    "back": "后 (+Y)",
    "left": "左 (-X)",
    "right": "右 (+X)",
}


def draw_db_settings_box(layout, scene):
    col = layout.column(align=True)
    lrow = col.row(align=True)
    lrow.prop(scene, "mc_pbr_library_db", text="资产库")
    lrow.operator("mc_pbr.reload_library", text="", icon="FILE_REFRESH")
    grow = col.row(align=True)
    grow.prop(scene, "mc_pbr_game_db", text="游戏库")
    grow.operator("mc_pbr.reload_roster", text="", icon="FILE_REFRESH")


def draw_palettes(layout, context):
    scene = context.scene
    item = core.active_set(scene)
    active_ch = core.active_channel_key(scene)
    is_non_color = active_ch != "albedo"
    cur_rgb = palette.get_brush_rgb_u8(context, scene, non_color=is_non_color)
    nr, ng, nb, nlabel = palette.CHANNEL_NEUTRALS.get(
        active_ch, (128, 128, 128, "中性 128")
    )

    # 1. Fixed 16-level 4-bit Grayscale Palette
    gbox = layout.box()
    ghdr = gbox.row(align=True)
    ghdr.label(text="4 位灰度")
    n_icon = palette.icon_id_for_rgb(nr, ng, nb)
    is_neutral = (
        cur_rgb is not None
        and abs(cur_rgb[0] - nr) <= 1
        and abs(cur_rgb[1] - ng) <= 1
        and abs(cur_rgb[2] - nb) <= 1
    )
    if n_icon:
        nop = ghdr.operator(
            "mc_pbr.pick_rgb_byte",
            text=nlabel,
            icon_value=n_icon,
            depress=is_neutral,
        )
    else:
        nop = ghdr.operator("mc_pbr.pick_rgb_byte", text=nlabel, depress=is_neutral)
    nop.r = nr
    nop.g = ng
    nop.b = nb
    nop.non_color = is_non_color

    gcol = gbox.column(align=True)
    for row_start in (0, 8):
        grow = gcol.row(align=True)
        for step, byte_val, _hex in palette.GRAY_4BIT_STEPS[row_start : row_start + 8]:
            icon_id = palette.icon_id_for_rgb(byte_val, byte_val, byte_val)
            matched = (
                cur_rgb is not None
                and abs(cur_rgb[0] - byte_val) <= 2
                and abs(cur_rgb[1] - byte_val) <= 2
                and abs(cur_rgb[2] - byte_val) <= 2
            )
            if icon_id:
                op = grow.operator(
                    "mc_pbr.pick_gray",
                    text="",
                    icon_value=icon_id,
                    depress=matched,
                )
            else:
                op = grow.operator(
                    "mc_pbr.pick_gray",
                    text=f"{step:X}",
                    depress=matched,
                )
            op.step = step

    # 2. Used Colors Swatch History Palette
    cur_srgb = palette.get_brush_rgb_u8(context, scene, non_color=False)
    used_hexes = palette.scene_used_hex_list(scene)

    ubox = layout.box()
    uhdr = ubox.row(align=True)
    uhdr.label(text=f"已用颜色 ({len(used_hexes)})")
    actions = uhdr.row(align=True)
    actions.operator("mc_pbr.add_used_color", text="", icon="ADD")
    ext = actions.row(align=True)
    ext.enabled = item is not None and item.albedo is not None
    ext.operator("mc_pbr.extract_texture_colors", text="", icon="EYEDROPPER")
    clr = actions.row(align=True)
    clr.enabled = len(used_hexes) > 0
    clr.operator("mc_pbr.clear_used_colors", text="", icon="TRASH")

    if not used_hexes:
        ubox.label(text="颜色画布落笔自动记录，或点 + / 吸管")
    else:
        ucol = ubox.column(align=True)
        for start in range(0, len(used_hexes), 8):
            urow = ucol.row(align=True)
            chunk = used_hexes[start : start + 8]
            for hex_code in chunk:
                r, g, b = palette.hex_to_rgb_u8(hex_code)
                icon_id = palette.icon_id_for_hex(hex_code)
                matched = (
                    cur_srgb is not None
                    and abs(cur_srgb[0] - r) <= 1
                    and abs(cur_srgb[1] - g) <= 1
                    and abs(cur_srgb[2] - b) <= 1
                )
                if icon_id:
                    op = urow.operator(
                        "mc_pbr.pick_used_color",
                        text="",
                        icon_value=icon_id,
                        depress=matched,
                    )
                else:
                    op = urow.operator(
                        "mc_pbr.pick_used_color",
                        text=hex_code[1:4],
                        depress=matched,
                    )
                op.hex_color = hex_code
            for _ in range(8 - len(chunk)):
                urow.label(text="", icon="BLANK1")


def draw_channels_and_palettes(layout, context):
    scene = context.scene
    item = core.active_set(scene)

    hdr = layout.row(align=True)
    if item is None:
        hdr.label(text="尚未选择材质", icon="INFO")
        hdr.operator("mc_pbr.new_set", text="新建", icon="ADD")
    else:
        hdr.label(text=f"{item.name}  ({item.resolution}px)", icon="IMAGE_DATA")
        owner = palette.active_paint_color_owner(context, scene)
        if owner is not None and hasattr(owner, "color"):
            picker = hdr.row(align=True)
            picker.ui_units_x = 2.6
            picker.prop(owner, "color", text="")

        col = layout.column(align=True)
        active_ch = core.active_channel_key(scene)
        can_opacity, opacity_reason = core.can_enable_opacity_on_set(scene, item)
        for ch in channels.CHANNELS:
            key = ch["key"]
            enabled = key == "albedo" or bool(getattr(item, f"use_{key}", False))
            image = getattr(item, key, None) if enabled else None
            is_active = enabled and active_ch == key

            row = col.row(align=True)
            if key == "albedo":
                toggle = row.row(align=True)
                toggle.enabled = False
                toggle.prop(item, "use_albedo", text="")
            elif key == "opacity":
                toggle = row.row(align=True)
                toggle.enabled = enabled or can_opacity
                toggle.prop(item, "use_opacity", text="")
            else:
                row.prop(item, f"use_{key}", text="")

            switch = row.row(align=True)
            switch.enabled = enabled and image is not None
            op = switch.operator(
                "mc_pbr.paint_channel",
                text=f"{ch['label']}  {ch['cn']}",
                depress=is_active,
            )
            op.channel = key

            reset = row.row(align=True)
            reset.enabled = enabled and image is not None
            op_reset = reset.operator("mc_pbr.reset_channel", text="", icon="LOOP_BACK")
            op_reset.channel = key

        if not can_opacity and not bool(item.use_opacity) and opacity_reason:
            tip = layout.row(align=True)
            tip.enabled = False
            tip.label(text=opacity_reason, icon="LOCKED")

        has_normal = bool(item.use_normal)
        has_height = bool(item.use_height)
        if has_height:
            nbox = layout.box()
            if has_normal:
                nrow = nbox.row(align=True)
                nrow.prop(item, "normal_mode", expand=True)
                nbox.operator(
                    "mc_pbr.bake_normal",
                    text="按 ±1/64 基准烘焙法线",
                    icon="RENDER_RESULT",
                )
            else:
                nbox.operator(
                    "mc_pbr.bake_normal",
                    text="按 ±1/64 基准烘焙到法线",
                    icon="RENDER_RESULT",
                )

    draw_palettes(layout, context)


def draw_stage_controls(layout, context):
    scene = context.scene
    col = layout.column(align=True)
    row = col.row(align=True)
    row.operator("mc_pbr.reset_preview_view", text="方块", icon="VIEWZOOM").target = "block"
    for key, label, _ in stacks.LAYOUTS:
        row.operator("mc_pbr.reset_preview_view", text=label).target = key
    row.operator("mc_pbr.refresh_preview", text="", icon="FILE_REFRESH")
    layout.prop(scene, "mc_pbr_relief", toggle=True)


def draw_blocks_section(layout, context, *, list_id: str = "wb_blocks"):
    scene = context.scene
    total = len(scene.mc_pbr_blocks)
    if total == 0:
        col = layout.column(align=True)
        col.label(text="未加载方块名单（先运行 minecraft roster）", icon="INFO")
        row = col.row(align=True)
        row.prop(scene, "mc_pbr_game_db", text="")
        row.operator("mc_pbr.reload_roster", text="同步", icon="FILE_REFRESH")
        return

    layout.row(align=True).prop(scene, "mc_pbr_block_filter", expand=True)

    row = layout.row()
    row.template_list(
        "MCPBR_UL_blocks",
        list_id,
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

    info_row = layout.row(align=True)
    if bool(getattr(block, "translucent", False)):
        info_row.label(text="透明渲染管线方块 · 支持半透明通道材质", icon="SHADING_RENDERED")
    else:
        info_row.enabled = False
        info_row.label(text="不透明管线方块 · 仅允许绑定不透明材质", icon="LOCKED")

    if scene.mc_pbr_status and scene.mc_pbr_status.startswith("拒绝绑定"):
        warn_row = layout.row(align=True)
        warn_row.alert = True
        warn_row.label(text=scene.mc_pbr_status, icon="ERROR")

    layout.prop(block, "show_faces", text="六个面独立材质")

    if block.show_faces:
        fcol = layout.column(align=True)
        for face in channels.FACE_SLOTS:
            fmat = (getattr(block, f"{face}_set", "") or "").strip()
            frow = fcol.row(align=True)
            frow.prop_search(
                block,
                f"{face}_set",
                scene,
                "mc_pbr_sets",
                text=SHORT_FACE_LABELS[face],
            )
            jump = frow.row(align=True)
            jump.enabled = core.set_by_name(scene, fmat) is not None
            jump.operator(
                "mc_pbr.focus_material", text="", icon="BRUSH_DATA"
            ).material_name = fmat

            clr = frow.row(align=True)
            clr.enabled = bool(fmat)
            clr.operator("mc_pbr.clear_face", text="", icon="X").face = face
    else:
        all_mat = (block.all_set or "").strip()
        frow = layout.row(align=True)
        frow.prop_search(block, "all_set", scene, "mc_pbr_sets", text="材质")
        if core.set_by_name(scene, all_mat) is not None:
            frow.operator(
                "mc_pbr.focus_material", text="", icon="BRUSH_DATA"
            ).material_name = all_mat
        elif core.active_set(scene) is not None:
            frow.operator("mc_pbr.bind_active_to_block", text="", icon="PASTEDOWN")


def draw_sets_section(layout, context, *, list_id: str = "wb_sets"):
    scene = context.scene
    row = layout.row()
    row.template_list(
        "MCPBR_UL_sets",
        list_id,
        scene,
        "mc_pbr_sets",
        scene,
        "mc_pbr_active_index",
        rows=10,
    )
    col = row.column(align=True)
    col.operator("mc_pbr.new_set", text="", icon="ADD")
    col.operator("mc_pbr.duplicate_set", text="", icon="DUPLICATE")
    col.operator("mc_pbr.rename_set", text="", icon="OUTLINER_DATA_FONT")
    col.operator("mc_pbr.delete_set", text="", icon="REMOVE")
