"""Channel definitions shared by the manager and the exporter."""
import numpy as np

HEIGHT_NEUTRAL = 128 / 255

CHANNELS = (
    {
        "key": "albedo",
        "label": "Color",
        "cn": "颜色",
        "colorspace": "sRGB",
        "default": 0.5,
    },
    {
        "key": "normal",
        "label": "Normal",
        "cn": "法线",
        "colorspace": "Non-Color",
        "default": None,  # special RGBA below
    },
    {
        "key": "height",
        "label": "Height",
        "cn": "高度",
        "colorspace": "Non-Color",
        "default": HEIGHT_NEUTRAL,
    },
    {
        "key": "ao",
        "label": "AO",
        "cn": "环境光遮蔽",
        "colorspace": "Non-Color",
        "default": 1.0,
    },
    {
        "key": "roughness",
        "label": "Roughness",
        "cn": "粗糙度",
        "colorspace": "Non-Color",
        "default": 0.5,
    },
    {
        "key": "metallic",
        "label": "Metallic",
        "cn": "金属度",
        "colorspace": "Non-Color",
        "default": 0.0,
    },
    {
        "key": "f0",
        "label": "F0",
        "cn": "电介质反射率",
        "colorspace": "Non-Color",
        "default": 10.0 / 255.0,
    },
    {
        "key": "emissive",
        "label": "Emissive",
        "cn": "自发光",
        "colorspace": "Non-Color",
        "default": 0.0,
    },
)

CHANNEL_KEYS = tuple(c["key"] for c in CHANNELS)
BY_KEY = {c["key"]: c for c in CHANNELS}
CHANNEL_ITEMS = [(c["key"], f'{c["label"]} {c["cn"]}', "") for c in CHANNELS]

FILE_NAMES = {c["key"]: f'{c["key"]}.png' for c in CHANNELS}

# Preview cube face slots. These are Blender axes, not Minecraft compass names.
FACE_SLOTS = ("top", "bottom", "front", "back", "left", "right")
FACE_LABELS = {
    "top": "Top (+Z)",
    "bottom": "Bottom (-Z)",
    "front": "Front (-Y)",
    "back": "Back (+Y)",
    "left": "Left (-X)",
    "right": "Right (+X)",
}

# Export face numbers used in <material>_<number>.png names.
FACE_NUMBERS = {
    "top": 1,
    "bottom": 2,
    "front": 3,
    "back": 4,
    "left": 5,
    "right": 6,
}

# The legacy/current workbench image names. New sets use MC_<set>_<Label>.
LEGACY_IMAGE_NAMES = {
    "albedo": "MC_Albedo",
    "normal": "MC_Normal",
    "height": "MC_Height",
    "ao": "MC_AO",
    "roughness": "MC_Roughness",
    "metallic": "MC_Metallic",
    "f0": "MC_F0",
    "emissive": "MC_Emissive",
}


def default_value(key: str) -> float:
    return float(BY_KEY[key]["default"])


def default_color(key: str) -> tuple[float, float, float, float]:
    if key == "normal":
        return (0.5, 0.5, 1.0, 1.0)
    value = default_value(key)
    return (value, value, value, 1.0)


def default_array(key: str, size: int) -> np.ndarray:
    arr = np.ones((size, size, 4), dtype=np.float32)
    if key == "normal":
        arr[..., 0] = 0.5
        arr[..., 1] = 0.5
        arr[..., 2] = 1.0
        arr[..., 3] = 1.0
    else:
        value = default_value(key)
        arr[..., :3] = value
        arr[..., 3] = 1.0
    return arr
