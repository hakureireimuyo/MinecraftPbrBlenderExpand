"""Compatibility entry points for the MC PBR manager."""
from .records import (
    FACE_SLOTS,
    BLOCK_FACE_ATTRS,
    BLOCK_FACE_LABELS,
    safe_filename,
    export_root_abs,
    unique_set_name,
    unique_block_name,
    active_set,
    active_block,
    active_channel_key,
)
from .images import (
    save_image_file,
    save_sources,
    save_all_sources,
)
from .materials import build_set_material
from .preview import (
    apply_cube_material,
    apply_block_preview,
    set_canvas_image,
    set_image_editor,
    apply_active_set,
    apply_channel,
    paint_channel,
    on_active_index_changed,
    on_active_channel_changed,
    on_active_block_changed,
)
from .texture_sets import (
    on_set_normal_changed,
    on_channel_usage_changed,
    ensure_current_set,
    create_set,
    rename_set,
    duplicate_set,
    delete_set,
    reset_channel,
    bake_normal_from_height,
)
from .blocks import (
    validate_block_resolution,
    on_block_show_faces_changed,
    on_block_face_changed,
    create_block,
    create_block_with_material,
    delete_block,
    clear_block_face,
    block_all_from_active,
)
from .exporter import (
    export_set,
    export_active,
    export_all,
)
from .handlers import (
    register_handlers,
    unregister_handlers,
)

# Kept for callers of the pre-1.5 facade.
_export_root_abs = export_root_abs
