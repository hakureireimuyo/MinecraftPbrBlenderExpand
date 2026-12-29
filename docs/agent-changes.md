# 改动与验证

## 2026-12-29

### 用 Blender 导出标准 GLB 和 PNG，校验后原子发布到 v2 游戏包

- 6.0 保留 `.blend` 与 `kind=library` 的画布、笔刷和配对草稿，删除 MCMD 编解码与旧游戏通道发布。用内置 glTF 导入导出器处理静态网格、逐角 UV、轴心、根空间框及绑定点灯。具名槽共享套装，新槽使用相对 URI 与切线。每套输出六张 PNG，包含中性图。占格、支撑与第二姿态不写入 GLB。
- 「发布材质」更新本地配对与引用套装；「发布当前定义 / 场景定义」一起写入 GLB 和引用贴图。每次提交使用同一写事务的快照调用用户指定的 `minecraft pack check --combine`。旧包、错库、非默认高度或 F0 用于新槽、缺失引用、碰撞变化及 SQL 错误均拒绝发布。导出中断保留已有草稿。
- `python3 -m unittest discover -s tests -v` 16 项通过；改动 Python 文件通过 Ruff。`python3 scripts/package.py` 校验 33 个模块，重复构建 ZIP 字节一致。按[联调命令](../README.md#生成示例与联调)使用 Blender 5.1.2 后台 `bpy` 和支持 v2 的游戏运行 `tests/blender_integration.py`，四档 PNG 读回、门凳姿态、绑定、编辑、WAL 与失败回滚通过。
- `scripts/build_examples.py` 分别生成完整和示例工程。用解压后的安装包重开，36 个完整定义与 6 个已发布示例的几何、UV、轴心、框和灯一致。游戏导出 78 个原件及另一套带依赖的 5 个原件，逐字节相同。Khronos 校验 36 个模型、8 个草稿、1 个显式贴图模型，0 错误、0 警告；未启用插件的 Blender 成功加载最后一个模型与 4 张贴图。
- 旧工程副本重发 34 个定义、6 套材质，既有 8 张对照图的 RGBA 完全一致，固定门场景与对照包逐像素相同。桌面交互、实际显卡和美术效果未验收。

## 2026-12-27

### 在 Blender 中预览和发布双格门与横向长凳

- 5.1 继续使用 MCMD v2。门用 `panel` 的物体原点定义铰链，开关与四向预览复用同一个集合。发布时校验占格、开门后的网格、框与绑定灯。长凳转向后保持占格最小角对齐。
- 示例工程增加连通的镂空门板、四个独立碰撞框的长凳和 `timber` 起始材质。切石机和栅栏留在草稿中。
- `python3 -m unittest discover -s tests` 通过 13 项。`python3 scripts/package.py` 校验并打包 28 个模块。Blender 5.1.2 的 `tests/blender_integration.py` 通过，含四向、开关、重开、发布与实际 `minecraft models` 校验。用安装包重开 `scripts/build_examples.py` 生成的 36 个游戏定义和 8 个示例，回导与对应的 MCMD 逐字节一致。

### 用一个 Blender 模型定义预览方块朝向、挂法和绑定灯

- 插件 5.0 按方块 ID 合并游戏名单。默认立方体使用六面配对，其他静态模型统一导出网格节点、原点、逐角 UV 和逐面材质。实体骨架及专用框留在制作工程中。
- MCMD v2 支持命名的节点与相对点灯。火把使用一个连通网格、一套材质和一个头部点灯。在场景中用集合实例预览落地、墙挂、半砖高度与熔炉朝向。占格、碰撞与选取独立。
- `python3 -m unittest discover -s tests` 通过 12 项。`python3 scripts/package.py` 校验并打包 28 个模块。Blender 5.1.2 后台运行 `tests/blender_integration.py` 通过，覆盖绑定、材质、交互框、布景、重开和局部发布。使用安装包重开 `scripts/build_examples.py` 生成的 34 个游戏定义及 7 个示例，回导与对应的 MCMD 字节一致。
