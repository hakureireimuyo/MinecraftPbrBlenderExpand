"""Build and update preview shader graphs."""
import bpy

from . import channels
from .records import channel_enabled, safe_filename


def _node(nodes, node_type: str, name: str, location):
    node = nodes.new(node_type)
    node.name = name
    node.label = name
    node.location = location
    return node


def _texture_node(nodes, item, key: str, location):
    img = getattr(item, key, None) if channel_enabled(item, key) else None
    if img is not None:
        node = nodes.new("ShaderNodeTexImage")
        node.image = img
        node.interpolation = "Closest"
        node.extension = "REPEAT"
    else:
        node = nodes.new("ShaderNodeRGB")
        node.outputs[0].default_value = channels.default_color(key)
    node.name = "MC_Tex_{:s}".format(channels.BY_KEY[key]["label"])
    node.label = node.name
    node.location = location
    return node


def _normal_preview_mode(item) -> str:
    """Return the usable preview branch, preferring the selected mode."""
    can_height = channel_enabled(item, "height") and item.height is not None
    can_normal = channel_enabled(item, "normal") and item.normal is not None
    if item.normal_mode == "HEIGHT":
        if can_height:
            return "HEIGHT"
        if can_normal:
            return "IMAGE"
    else:
        if can_normal:
            return "IMAGE"
        if can_height:
            return "HEIGHT"
    return ""


def _height_scale(item):
    width, height = item.height.size
    depth = 0.1 * max(0.0, float(item.normal_strength))
    return (max(1, width) * depth, max(1, height) * depth, 1.0)


def _build_pixel_height(nodes, links, item, bsdf, center):
    # Forward differences also capture alternating one-pixel ridges, which
    # disappear with centered differences. Never differentiate a filtered image.
    width, height = item.height.size
    uv = _node(nodes, "ShaderNodeTexCoord", "MC_Height_UV", (-1800, -2450))
    center.location = (-1250, -2250)
    center.interpolation = "Closest"
    links.new(uv.outputs["UV"], center.inputs["Vector"])
    gradient = _node(nodes, "ShaderNodeCombineXYZ", "MC_Height_Gradient", (-760, -2550))
    gradient.inputs["Z"].default_value = 1.0
    for axis, offset, y in (("X", (1 / max(1, width), 0, 0), -2600),
                            ("Y", (0, 1 / max(1, height), 0), -2950)):
        shift = _node(nodes, "ShaderNodeVectorMath", "MC_Height_Offset_" + axis, (-1530, y))
        shift.operation = "ADD"
        shift.inputs[1].default_value = offset
        links.new(uv.outputs["UV"], shift.inputs[0])
        neighbor = _node(nodes, "ShaderNodeTexImage", "MC_Height_Next_" + axis, (-1250, y))
        neighbor.image = center.image
        neighbor.interpolation = "Closest"
        neighbor.extension = "REPEAT"
        links.new(shift.outputs[0], neighbor.inputs["Vector"])
        diff = _node(nodes, "ShaderNodeMath", "MC_Height_Delta_" + axis, (-980, y))
        diff.operation = "SUBTRACT"
        links.new(center.outputs["Color"], diff.inputs[0])
        links.new(neighbor.outputs["Color"], diff.inputs[1])
        links.new(diff.outputs[0], gradient.inputs[axis])

    slope = _node(nodes, "ShaderNodeVectorMath", "MC_Height_Slope", (-550, -2550))
    slope.operation = "MULTIPLY"
    slope.inputs[1].default_value = _height_scale(item)
    links.new(gradient.outputs[0], slope.inputs[0])
    unit = _node(nodes, "ShaderNodeVectorMath", "MC_Height_Unit", (-350, -2550))
    unit.operation = "NORMALIZE"
    links.new(slope.outputs[0], unit.inputs[0])
    encoded = _node(nodes, "ShaderNodeVectorMath", "MC_Height_RGB", (-150, -2550))
    encoded.operation = "MULTIPLY_ADD"
    encoded.inputs[1].default_value = (0.5, 0.5, 0.5)
    encoded.inputs[2].default_value = (0.5, 0.5, 0.5)
    links.new(unit.outputs[0], encoded.inputs[0])
    normal = _node(nodes, "ShaderNodeNormalMap", "MC_Height_Normal", (90, -2550))
    normal.space = "TANGENT"
    links.new(encoded.outputs[0], normal.inputs["Color"])
    links.new(normal.outputs["Normal"], bsdf.inputs["Normal"])
    _mask_relief_bump(nodes, links, normal)


def _mask_relief_bump(nodes, links, normal):
    # The companion mesh already has flat tops and actual side walls.
    flag = _node(nodes, "ShaderNodeAttribute", "MC_Relief_Object", (-350, -2900))
    flag.attribute_type = "OBJECT"
    flag.attribute_name = "mc_pbr_is_relief"
    mask = _node(nodes, "ShaderNodeMath", "MC_Relief_BumpMask", (-120, -2900))
    mask.operation = "SUBTRACT"
    mask.inputs[0].default_value = 1.0
    links.new(flag.outputs["Fac"], mask.inputs[1])
    links.new(mask.outputs[0], normal.inputs["Strength"])


def _build_normal_nodes(nodes, links, item, bsdf):
    """Build the available pixel-height or normal map preview branch."""
    strength = max(0.0, float(item.normal_strength))
    mode = _normal_preview_mode(item)
    if mode == "HEIGHT":
        tex_height = _texture_node(nodes, item, "height", (-1100, 50))
        _build_pixel_height(nodes, links, item, bsdf, tex_height)
        return

    if mode != "IMAGE":
        return
    tex_normal = _texture_node(nodes, item, "normal", (-1100, 50))
    normal_map = _node(nodes, "ShaderNodeNormalMap", "MC_NormalMap", (650, 50))
    normal_map.space = "TANGENT"
    normal_map.inputs["Strength"].default_value = min(10.0, strength)
    links.new(tex_normal.outputs["Color"], normal_map.inputs["Color"])
    links.new(normal_map.outputs["Normal"], bsdf.inputs["Normal"])


def _normal_graph_matches(item) -> bool:
    material = item.material
    if material is None or not material.use_nodes or material.node_tree is None:
        return False
    nodes = material.node_tree.nodes
    has_bump = nodes.get("MC_Height_Bump") is not None
    has_height = nodes.get("MC_Height_Normal") is not None
    has_normal_map = nodes.get("MC_NormalMap") is not None
    mode = _normal_preview_mode(item)
    if mode == "HEIGHT":
        return has_height and not has_bump and not has_normal_map
    if mode == "IMAGE":
        return has_normal_map and not has_bump and not has_height
    return not has_bump and not has_normal_map and not has_height


def _connect_albedo_alpha(tree, texture, bsdf):
    # Also upgrade existing managed graphs without rebuilding custom node edits.
    if texture and texture.type == "TEX_IMAGE" and bsdf and bsdf.type == "BSDF_PRINCIPLED":
        alpha = bsdf.inputs["Alpha"]
        if not alpha.is_linked:
            tree.links.new(texture.outputs["Alpha"], alpha)


def build_set_material(item, force: bool = False):
    material = item.material
    if material and not force and material.node_tree and _normal_preview_mode(item) == "HEIGHT":
        tree = material.node_tree
        old = tree.nodes.get("MC_Height_Bump")
        center = tree.nodes.get("MC_Tex_Height")
        bsdf = tree.nodes.get("MC_Principled")
        if old and center and center.type == "TEX_IMAGE" and center.image == item.height and bsdf:
            # Migrate just the generated height branch, keeping paint and other shader nodes intact.
            active = tree.nodes.active
            if active == old:
                active = center
            tree.nodes.remove(old)
            _build_pixel_height(tree.nodes, tree.links, item, bsdf, center)
            tree.nodes.active = active
    if (
        material is not None
        and not force
        and material.use_nodes
        and len(material.node_tree.nodes) > 0
        and _normal_graph_matches(item)
    ):
        tree = material.node_tree
        normal = tree.nodes.get("MC_Height_Normal")
        if normal and not normal.inputs["Strength"].is_linked:
            _mask_relief_bump(tree.nodes, tree.links, normal)
        _connect_albedo_alpha(tree, tree.nodes.get("MC_Tex_Color"), tree.nodes.get("MC_Principled"))
        return material

    if material is None:
        material = bpy.data.materials.new(
            "MC_Preview_{:s}".format(safe_filename(item.name))
        )
        item.material = material
    material.use_nodes = True
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()

    output = _node(nodes, "ShaderNodeOutputMaterial", "MC_Output", (1250, 0))
    bsdf = _node(nodes, "ShaderNodeBsdfPrincipled", "MC_Principled", (1000, 0))
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

    tex_albedo = _texture_node(nodes, item, "albedo", (-1100, 450))
    _connect_albedo_alpha(material.node_tree, tex_albedo, bsdf)
    tex_ao = _texture_node(nodes, item, "ao", (-1100, -750))
    tex_roughness = _texture_node(nodes, item, "roughness", (-1100, 850))
    tex_metallic = _texture_node(nodes, item, "metallic", (-1100, -1150))
    tex_f0 = _texture_node(nodes, item, "f0", (-1100, -1550))
    tex_emissive = _texture_node(nodes, item, "emissive", (-1100, -1950))

    ao_mix = _node(nodes, "ShaderNodeMixRGB", "MC_AO_Multiply", (-500, 450))
    ao_mix.blend_type = "MULTIPLY"
    ao_mix.inputs[0].default_value = 1.0
    links.new(tex_albedo.outputs["Color"], ao_mix.inputs[1])
    links.new(tex_ao.outputs["Color"], ao_mix.inputs[2])
    links.new(ao_mix.outputs["Color"], bsdf.inputs["Base Color"])

    def to_value(texture, location, name):
        conv = _node(nodes, "ShaderNodeRGBToBW", name, location)
        links.new(texture.outputs["Color"], conv.inputs["Color"])
        return conv

    rough_value = to_value(tex_roughness, (-850, 850), "MC_Roughness_Value")
    links.new(rough_value.outputs["Val"], bsdf.inputs["Roughness"])

    metal_value = to_value(tex_metallic, (-850, -1150), "MC_Metallic_Value")
    links.new(metal_value.outputs["Val"], bsdf.inputs["Metallic"])

    f0_value = to_value(tex_f0, (-850, -1550), "MC_F0_Value")
    spec_level = _node(nodes, "ShaderNodeMath", "MC_SpecularLevel", (-600, -1550))
    spec_level.operation = "MULTIPLY"
    spec_level.use_clamp = True
    spec_level.inputs[1].default_value = 12.5
    links.new(f0_value.outputs["Val"], spec_level.inputs[0])
    links.new(spec_level.outputs[0], bsdf.inputs["Specular IOR Level"])

    _build_normal_nodes(nodes, links, item, bsdf)

    emissive_value = to_value(tex_emissive, (-850, -1950), "MC_Emissive_Value")
    emission_strength = _node(nodes, "ShaderNodeMath", "MC_EmissiveStrength", (-600, -1950))
    emission_strength.operation = "MULTIPLY"
    emission_strength.inputs[1].default_value = 6.0
    links.new(emissive_value.outputs["Val"], emission_strength.inputs[0])
    links.new(tex_albedo.outputs["Color"], bsdf.inputs["Emission Color"])
    links.new(emission_strength.outputs[0], bsdf.inputs["Emission Strength"])

    return material


def ensure_set_material(item):
    if item is None:
        return None
    build_set_material(item)
    return item.material


def missing_material():
    material = bpy.data.materials.get("MC_Preview_Missing")
    if material is None:
        material = bpy.data.materials.new("MC_Preview_Missing")
    if material.use_nodes and len(material.node_tree.nodes) > 0:
        return material
    material.use_nodes = True
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()
    output = _node(nodes, "ShaderNodeOutputMaterial", "MC_Missing_Output", (300, 0))
    bsdf = _node(nodes, "ShaderNodeBsdfPrincipled", "MC_Missing_BSDF", (0, 0))
    bsdf.inputs["Base Color"].default_value = (0.8, 0.02, 0.5, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.6
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    return material


def update_normal_strength_nodes(item) -> bool:
    """Lightweight slider update: only change the existing normal node values."""
    material = item.material
    if material is None or not material.use_nodes or material.node_tree is None:
        return False
    nodes = material.node_tree.nodes
    strength = max(0.0, float(item.normal_strength))
    mode = _normal_preview_mode(item)
    if mode == "HEIGHT":
        slope = nodes.get("MC_Height_Slope")
        if slope is None or not _normal_graph_matches(item):
            return False
        slope.inputs[1].default_value = _height_scale(item)
        return True
    if mode != "IMAGE":
        return False
    normal_map = nodes.get("MC_NormalMap")
    if normal_map is None or nodes.get("MC_Height_Bump") is not None:
        return False
    normal_map.inputs["Strength"].default_value = min(10.0, strength)
    return True
