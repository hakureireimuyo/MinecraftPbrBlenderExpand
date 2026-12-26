"""Scene-local, reusable material-preview stage; never replace the user's camera or world."""
from __future__ import annotations

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from mathutils import Vector

from ..domain.channels import FACE_SLOTS
from . import stacks

_VIEW = Vector((-4, 6, -3.5)).to_track_quat("-Z", "Y")
_RIGHT = _VIEW @ Vector((1, 0, 0))
_UP = _VIEW @ Vector((0, 1, 0))
_BACK = Vector((-_RIGHT.y, _RIGHT.x, 0))
_REAR_ROW = "mc_pbr_rear_row"
_UV = ((0, 0), (1, 0), (1, 1), (0, 1))
_STUDIO_TAG = "mc_pbr_preview_studio"
_ROLE = "mc_pbr_preview_role"


def _studio_collection(scene):
    return next((c for c in scene.collection.children if c.get(_STUDIO_TAG)), None)


def _mesh_for_role(collection, role):
    if collection:
        return next(
            (
                obj
                for obj in collection.objects
                if obj.type == "MESH" and obj.get(_ROLE) == role
            ),
            None,
        )
    return None


def preview_cube(scene):
    cube = _mesh_for_role(_studio_collection(scene), "block")
    if cube is not None:
        return cube
    legacy = scene.objects.get("MC_PreviewBlock")
    return legacy if legacy and legacy.type == "MESH" else None


def _mesh(name, vertices, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    uv = mesh.uv_layers.new(name="Block UV")
    for polygon in mesh.polygons:
        for i, point in zip(polygon.loop_indices, _UV):
            uv.data[i].uv = point
    return mesh


def _plane_mesh(name, width, height):
    x, y = width / 2, height / 2
    return _mesh(name, [(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)], [(0, 1, 2, 3)])


def _studio_object(collection, data, role):
    obj = bpy.data.objects.new(data.name, data)
    obj[_ROLE] = role
    obj.hide_render = True
    collection.objects.link(obj)
    return obj


def _make_cube(collection, scene, base):
    vertices = [
        (-1, -1, -1),
        (1, -1, -1),
        (1, 1, -1),
        (-1, 1, -1),
        (-1, -1, 1),
        (1, -1, 1),
        (1, 1, 1),
        (-1, 1, 1),
    ]
    faces = [
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
        (4, 5, 6, 7),
        (3, 2, 1, 0),
    ]
    cube = _studio_object(collection, _mesh("MC_PreviewBlock", vertices, faces), "block")
    if base:
        cube.location = base.location + Vector((0, 0, 1.1))
        if base.get(_ROLE) == "floor":
            cube.location -= 2.1 * _RIGHT
    else:
        right = max(
            (
                (obj.matrix_world @ Vector(corner)).x
                for obj in scene.objects
                if obj.type == "MESH" and obj != cube
                for corner in obj.bound_box
            ),
            default=-14,
        )
        cube.location = (right + 14, 0, 1)
    return cube


def _ensure_floor(collection, base, center):
    if base and base.get(_ROLE) == "floor":
        return base
    mesh = _plane_mesh("MC_PreviewFloor", 9.0, 4.8)
    if base:
        old = base.data
        for mat in old.materials:
            mesh.materials.append(mat)
        base.data = mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
        bevel = base.modifiers.get("Soft edges")
        if bevel and bevel.type == "BEVEL":
            base.modifiers.remove(bevel)
        base[_ROLE] = "floor"
    else:
        base = _studio_object(collection, mesh, "floor")
    if not mesh.materials:
        mat = bpy.data.materials.new("MC_PreviewFloor")
        mat.use_nodes = True
        shader = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value = (0.075, 0.085, 0.10, 1)
        shader.inputs["Roughness"].default_value = 0.85
        mesh.materials.append(mat)
    base.location = center + 2.1 * _RIGHT - Vector((0, 0, 1.1))
    base.rotation_euler.z = _RIGHT.xy.angle_signed(Vector((1, 0)))
    return base


def stack_object(scene, layout):
    return _mesh_for_role(_studio_collection(scene), "stack_" + layout)


def remove_legacy_relief(scene):
    collection = _studio_collection(scene)
    obj = _mesh_for_role(collection, "relief")
    if obj and obj.get("mc_pbr_is_relief"):
        mesh = obj.data
        collection.objects.unlink(obj)
        if not obj.users:
            bpy.data.objects.remove(obj)
        if not mesh.users:
            bpy.data.meshes.remove(mesh)


def _ensure_stacks(collection, floor, center):
    migrating = not collection.get(_REAR_ROW)
    if not floor.get(_REAR_ROW) and len(floor.data.vertices) == 4:
        if floor.data.users > 1:
            floor.data = floor.data.copy()
        for vertex in floor.data.vertices:
            vertex.co.x = -8.5 if vertex.co.x < 0 else 8.5
            vertex.co.y = -2.4 if vertex.co.y < 0 else 17.5
        floor.data.update()
        floor[_REAR_ROW] = True

    for layout, label, across in stacks.LAYOUTS:
        role = "stack_" + layout
        obj = _mesh_for_role(collection, role)
        if obj is not None and not migrating:
            continue
        if obj is None:
            vertices, faces = stacks.geometry(layout)
            mesh = _mesh("MC PBR · " + label, vertices, faces)
            obj = _studio_object(collection, mesh, role)
            obj.hide_select = True
        obj.location = center + across * _RIGHT + 14 * _BACK - Vector((0, 0, 1.1))
    collection[_REAR_ROW] = True


def upgrade_stack_layout(scene):
    remove_legacy_relief(scene)
    collection = _studio_collection(scene)
    if collection and not collection.get(_REAR_ROW) and _mesh_for_role(collection, "stack_paving"):
        ensure_studio(scene)


def face_plane(scene, face):
    plane = _mesh_for_role(_studio_collection(scene), "face_" + face)
    if plane is not None:
        return plane
    legacy = scene.objects.get("MC_FacePlane_" + face.capitalize())
    return legacy if legacy and legacy.type == "MESH" else None


def _ensure_samples(scene, collection, center):
    labels = {obj.get(_ROLE) for obj in collection.objects if obj.type == "FONT"}
    for index, face in enumerate(FACE_SLOTS):
        row, col = divmod(index, 3)
        plane = face_plane(scene, face)
        if plane is None:
            mesh = _plane_mesh("MC_FacePlane_" + face.capitalize(), 1.32, 1.32)
            plane = _studio_object(collection, mesh, "face_" + face)
            plane.location = center + (2.45 + col * 1.64) * _RIGHT + (1.58 - row * 1.78) * _UP
            plane.rotation_euler = _VIEW.to_euler()
        role = "label_" + face
        if role in labels or plane.get(_ROLE) != "face_" + face:
            continue
        font = bpy.data.curves.new("MC_Label_" + face.capitalize(), "FONT")
        font.body = face.upper()
        font.align_x = "CENTER"
        font.align_y = "CENTER"
        font.size = 0.19
        label = _studio_object(collection, font, role)
        label.parent = plane
        label.location = (0, -0.83, 0.01)
        label.hide_select = True


def ensure_studio(scene):
    cube = preview_cube(scene)
    collection = _studio_collection(scene)
    if collection is None:
        collection = bpy.data.collections.new("MC PBR · 材质预览台")
        collection[_STUDIO_TAG] = True
        scene.collection.children.link(collection)
    base = _mesh_for_role(collection, "floor") or _mesh_for_role(collection, "base")
    if cube is None:
        cube = _make_cube(collection, scene, base)
    center = cube.matrix_world.translation.copy() if cube.parent else cube.location.copy()
    floor = _ensure_floor(collection, base, center)
    _ensure_samples(scene, collection, center)
    _ensure_stacks(collection, floor, center)
    return cube


def _iter_screens(context):
    seen = []
    scr = getattr(context, "screen", None)
    if scr is not None:
        seen.append(scr)
        yield scr
    wm = getattr(context, "window_manager", None) or getattr(bpy.context, "window_manager", None)
    if wm is not None:
        for win in wm.windows:
            if win.screen is not None and not any(win.screen == s for s in seen):
                seen.append(win.screen)
                yield win.screen


def preview_area(context):
    if context.area and context.area.type == "VIEW_3D":
        return context.area
    for screen in _iter_screens(context):
        found = max(
            (a for a in screen.areas if a.type == "VIEW_3D"),
            key=lambda a: a.width * a.height,
            default=None,
        )
        if found is not None:
            return found
    return None


def _frame_objects(area, view, objects):
    """Fit inside the *visible* part of a split Texture Paint viewport."""
    window = next(r for r in area.regions if r.type == "WINDOW")
    left, right = 0, window.width
    for r in area.regions:
        if r.width <= 1:
            continue
        if r.type == "TOOLS":
            left = max(left, r.x + r.width - window.x)
        elif r.type == "UI":
            right = min(right, r.x - window.x)
    width = max(1, right - left)
    points = [obj.matrix_world @ Vector(v) for obj in objects for v in obj.bound_box]
    center = sum(points, Vector()) / len(points)
    view.view_location = center
    view.view_distance = max(0.1, max((p - center).length for p in points) * 4)
    view.update()
    corners = [location_3d_to_region_2d(window, view, p) for p in points]
    xs, ys = zip(*corners)
    midpoint = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    center = region_2d_to_location_3d(window, view, midpoint, center)
    view.view_location = center
    margin = 0.72 if len(objects) == 1 else 0.90
    view.view_distance *= (
        max((max(xs) - min(xs)) / width, (max(ys) - min(ys)) / max(1, window.height))
        / margin
    )
    view.update()
    target = ((left + right) / 2, window.height / 2)
    view.view_location += center - region_2d_to_location_3d(window, view, target, center)
    view.update()


def _window_for_area(context, target_area):
    wm = getattr(context, "window_manager", None) or getattr(bpy.context, "window_manager", None)
    if wm is not None:
        for win in wm.windows:
            if win.screen and any(a == target_area for a in win.screen.areas):
                return win
    return getattr(context, "window", None)


def _frame_studio_in_area(context, area, cube, *, cube_only=False, sample=None):
    space = area.spaces.active
    context.view_layer.update()
    if space.local_view:
        cube.local_view_set(space, True)
        collection = _studio_collection(context.scene)
        if collection is not None:
            for obj in collection.objects:
                obj.local_view_set(space, True)
    if not cube_only and context.mode == "OBJECT" and cube.name in context.view_layer.objects:
        for obj in context.selected_objects:
            obj.select_set(False)
        cube.select_set(True)
        context.view_layer.objects.active = cube
    space.overlay.show_relationship_lines = False
    space.shading.type = "MATERIAL"
    space.shading.use_scene_lights = False
    space.shading.use_scene_world = False
    if context.preferences.studio_lights.get("studio.exr"):
        space.shading.studio_light = "studio.exr"
    region = space.region_3d
    region.view_perspective = "ORTHO"
    region.view_rotation = _VIEW
    objects = [sample if sample is not None else cube]
    if not cube_only:
        collection = _studio_collection(context.scene)
        if collection:
            objects.extend(
                o
                for o in collection.objects
                if o.get(_ROLE, "").startswith(("stack_", "face_"))
            )
    _frame_objects(area, region, objects)
    area.tag_redraw()


def frame_studio(context, cube, *, cube_only=False, sample=None):
    """Adjust the active or largest 3D Viewport, even when invoked from the MC PBR editor."""
    if cube is None:
        return
    area = context.area if (context.area and context.area.type == "VIEW_3D") else preview_area(context)
    if area is None or area.type != "VIEW_3D":
        return
    if context.area == area:
        _frame_studio_in_area(context, area, cube, cube_only=cube_only, sample=sample)
        return
    window_reg = next((r for r in area.regions if r.type == "WINDOW"), None)
    win = _window_for_area(context, area)
    override_kwargs = {"area": area}
    if window_reg is not None:
        override_kwargs["region"] = window_reg
    if win is not None:
        override_kwargs["window"] = win
    with context.temp_override(**override_kwargs):
        _frame_studio_in_area(context, area, cube, cube_only=cube_only, sample=sample)
