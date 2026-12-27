# 改动与验证

## 2026-12-27

### 在 Blender 中预览和发布双格门与横向长凳

- 5.1 继续使用 MCMD v2。门用 `panel` 的物体原点定义铰链，开关与四向预览复用同一个集合。发布时校验占格、开门后的网格、框与绑定灯。长凳转向后保持占格最小角对齐。
- 示例工程增加连通的镂空门板、四个独立碰撞框的长凳和 `timber` 起始材质。切石机和栅栏留在草稿中。
- `python3 -m unittest discover -s tests` 通过 13 项。`python3 scripts/package.py` 校验并打包 28 个模块。Blender 5.1.2 的 `tests/blender_integration.py` 通过，含四向、开关、重开、发布与实际 `minecraft models` 校验。用安装包重开 `scripts/build_examples.py` 生成的 36 个游戏定义和 8 个示例，回导与对应的 MCMD 逐字节一致。

### 用一个 Blender 模型定义预览方块朝向、挂法和绑定灯

- 插件 5.0 按方块 ID 合并游戏名单。默认立方体使用六面配对，其他静态模型统一导出网格节点、原点、逐角 UV 和逐面材质。实体骨架及专用框留在制作工程中。
- MCMD v2 支持命名的节点与相对点灯。火把使用一个连通网格、一套材质和一个头部点灯。在场景中用集合实例预览落地、墙挂、半砖高度与熔炉朝向。占格、碰撞与选取独立。
- `python3 -m unittest discover -s tests` 通过 12 项。`python3 scripts/package.py` 校验并打包 28 个模块。Blender 5.1.2 后台运行 `tests/blender_integration.py` 通过，覆盖绑定、材质、交互框、布景、重开和局部发布。使用安装包重开 `scripts/build_examples.py` 生成的 34 个游戏定义及 7 个示例，回导与对应的 MCMD 字节一致。
