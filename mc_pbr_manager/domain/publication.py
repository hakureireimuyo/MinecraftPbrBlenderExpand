"""Separate authoring saves from explicit publication of a complete, checked batch."""
from pathlib import Path
from tempfile import TemporaryDirectory

from ..storage import db, pack, png
from ..studio import assets, gltf
from . import models, records, texture_sets


def _paint(scene):
    texture_sets.save_library(scene)
    return {r['name']: r for r in db.load_library_materials(records.library_db_abs(scene))}


def _textures(paint, names, explicit):
    if missing := names - paint.keys():
        raise ValueError(f'制作母库缺少网格材质 {sorted(missing)}，请加载相应的 library.sqlite')
    for name in names:
        pack.material_key(name)
        if name in explicit:
            rows = paint[name]['channels']
            if any(rows[k][0] != 'default' for k in ('height', 'f0')):
                raise ValueError(f'{name}: 新网格槽使用标准 glTF 贴图，不能表达高度或独立 F0；请改用约定槽或关闭这两个通道')
    selected = {name: paint[name] for name in sorted(names)}
    return png.encode(selected.values()), selected


def publish_materials(scene):
    game = records.game_executable()
    path = records.game_db_abs(scene)
    states = pack.model_roster(path)
    paint = _paint(scene)
    entries, drafts = pack.roster(path, records.library_db_abs(scene))
    bindings = [b for b in entries if b['id'] in drafts]
    names = {name for b in entries for name in pack.referenced(b) if name in paint}
    by_material = {item.material: item.name for item in scene.mc_pbr_sets if item.material}
    explicit = set()
    for root in assets.roots(scene):
        key = root.mc_model.key
        if root.mc_model.kind != 'MESH' or key not in states:
            continue
        for obj in assets.members(root):
            if obj.mc_model.role != 'PART':
                continue
            for i in {p.material_index for p in obj.data.polygons}:
                if i < len(obj.material_slots) and (name := by_material.get(obj.material_slots[i].material)):
                    names.add(name)
                    if name not in models.NAMED_SLOTS.get(key, ()):
                        explicit.add(name)
    files, selected = _textures(paint, names, explicit)
    pack.publish(path, game, files, bindings, selected)
    return f'已发布 v2：{len(bindings)} 个方块配对、{len(names)} 套材质（{len(files)} 张 PNG）'


def check_model(context, key, model, mode):
    models.validate_game_model(key, model, mode)
    with TemporaryDirectory() as folder:
        path = Path(folder) / (key + '.glb')
        path.write_bytes(gltf.export(context, key, model))
        pack.check(records.game_executable(), 'models', path)


def publish_models(context, changes):
    scene = context.scene
    path, game = records.game_db_abs(scene), records.game_executable()
    states = pack.model_roster(path)
    explicit = set()
    for key, model in changes.items():
        models.validate_game_model(key, model, states.get(key))
        explicit.update(models.material_names({key: model}) - models.NAMED_SLOTS.get(key, set()))
    files, selected = _textures(_paint(scene), models.material_names(changes), explicit)
    for key, model in changes.items():
        files[f'models/blocks/{key}.glb'] = gltf.export(context, key, model)
    pack.publish(path, game, files, records=selected)
    return f'已发布 v2：{len(changes)} 个 GLB、{len(files) - len(changes)} 张 PNG，重启游戏后生效'
