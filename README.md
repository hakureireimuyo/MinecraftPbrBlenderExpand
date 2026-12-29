# MC PBR Model and Texture Manager 6.0.1

在 Blender 5.1+ 中同时编辑多个模型、摆放实例、绘制九通道 PBR 材质，并绑定交互框和点光源。每个方块 ID 只制作一个模型。游戏负责记录每次放置的朝向、挂法和开关状态。

**从这里开始** · [模型、材质与绑定操作](docs/models.md) · [像素绘制和调色](docs/workflow.md)

1. 使用支持 v2 的 RustMinecraft，在新路径运行 `minecraft roster --output work/materials.sqlite`。在插件偏好设置中把「游戏校验程序」指向可信的 `minecraft` 可执行文件绝对路径。保留 Blender 内置的 glTF 2.0 导入导出器。
2. 在 3D 视图按 `N` 打开「MC PBR」。将「v2 游戏包」指向新包，「内置 GLB 目录」指向游戏的 `crates/mc-content/models/`。刷新名单，载入方块或从模板开始。每个 ID 只建一个定义，用集合实例预览不同朝向。
3. 默认立方体边长 2 BU，对应游戏一格，使用六面配对。其他方块使用网格、活动 UV 和原生材质槽。分别编辑碰撞和选取，显式绑定点光源。保存 `.blend` 和 `library.sqlite` 不会发布。
4. 「发布材质」更新本地配对及引用的贴图；「发布当前定义」或「发布场景定义」更新模型及 UV 材质。每次操作把整批标准原件写入同一个事务，调用游戏校验后才提交。运行 `minecraft pack check --combine work/materials.sqlite` 复核，指定 `MC_RESOURCE_PACK` 后重启游戏。

**使用配套工程：** 安装插件 ZIP 后，另行解压工程 ZIP。打开 `examples/examples.blend` 或 `blocks/blocks.blend`，保留各自目录里的母库、模型和游戏包，不必重新创建名单。换机器后需要重新指定游戏校验程序。画布切换和恢复规则见[绘制工作流](docs/workflow.md)。

**从 5.1 升级：** 先备份旧工程、母库和游戏库。在工程副本上使用配套的 `library.sqlite`，另建 v2 游戏包并核对配对后重新发布。6.0 不读写旧 MCMD 文件或 v1 游戏包，不要改版本号或用游戏包替代母库。没有对应母库时，标准 PNG 不足以恢复原始绘制开关和标量画布。栅栏、切石机为未注册草稿，骨架与实体专用框留在 `.blend`。

---

## 仓库目录结构

```text
MinecraftPbrBlenderExpand/
├── mc_pbr_manager/              # Blender 可安装插件包核心源码
│   ├── __init__.py              # bl_info 元信息与插件生命周期入口
│   ├── core.py                  # 统一领域与生命周期门面（Facade）
│   ├── domain/                  # 领域模型与业务规则层
│   │   ├── models.py            # 静态制作快照、几何和放置约束
│   │   ├── publication.py       # 按操作选择模型、配对与实际引用的画布
│   │   ├── channels.py          # 9 通道规格、默认中性值与六面方位常量
│   │   ├── records.py           # 场景状态查询、双库路径解析与半透明资格判定
│   │   ├── texture_sets.py      # 材质资产 CRUD、脏画布增量刷盘与高度转法线烘焙
│   │   └── blocks.py            # 游戏方块名册同步、面分辨率/半透明校验与原子发布
│   ├── storage/                 # 持久化与内存像素层
│   │   ├── db.py                # 私有制作母库、配对草稿与九通道画布
│   │   ├── pack.py / png.py     # v2 名单、SQLAR 原件与事务校验 / 六类 PNG
│   │   ├── images.py            # 纯内存 bpy.types.Image 像素读写与脏标记管理
│   │   └── handlers.py          # Blender 保存/加载/撤销持久化生命周期钩子
│   ├── studio/                  # 3D 预览台与几何浮雕层
│   │   ├── assets.py / mesh_uv.py # 定义、实例、框、灯、材质槽与活动 UV
│   │   ├── gltf.py / gltf_import.py # Blender glTF 导出扩展与静态定义回读
│   │   ├── templates.py         # 连通火把网格、UV 和灯
│   │   ├── stage.py             # 场景局部预览台集合构建与 3D 视口相机聚焦
│   │   ├── stacks.py            # 连续体素阵列几何生成（地铺 / 墙面 / 阶梯，无内部重合面）
│   │   ├── materials.py         # Principled BSDF + 逐像素前向差分高度/切线法线节点图
│   │   ├── preview.py           # 方块六面材质绑定与 Image Editor 绘制画布联动
│   │   └── relief.py            # Geometry Nodes 有符号像素几何浮雕生成器
│   └── ui/                      # 界面、属性、操作符与独立工作台层
│       ├── models.py            # 3D 视图建模侧栏和显式绑定操作
│       ├── props.py             # RNA PropertyGroup、UIList 与 Scene 属性注册
│       ├── palette.py           # 4 位灰度色板、已用颜色追踪与自定义色块图标渲染
│       ├── operators.py         # 材质/数据库/通道/预览/色板全部 Blender Operator
│       ├── panels.py            # 模块化面板绘制组件
│       └── workbench.py         # 独立「MC PBR 工作台」编辑器类型与属性栏头部集成
├── docs/                        # 详细设计、协议与使用文档
│   ├── README.md                # 文档导航索引
│   ├── architecture.md          # 插件四层架构、模块边界与关键机制说明
│   ├── sqlite-protocol.md       # 制作母库、PNG 映射与 v2 发布边界
│   └── workflow.md              # 美术制作、调色、预览与游戏联调完整工作流
├── scripts/
│   ├── build_examples.py        # 生成可移植示例或完整模型工程
│   └── package.py               # AST 静态导入校验与纯净 Blender 插件 ZIP 打包脚本
├── tests/
│   ├── blender_integration.py    # Blender 与真实游戏可执行文件联调
│   ├── blender_paint.py          # 画布切换、重开工程、发布及 ORM 像素回读
│   ├── blender_png.py / blender_publication.py # 真实 PNG 读回、模型发布和失败保护
│   ├── test_models.py / test_pack.py # 建模约束、名单与 SQLite 事务
│   └── test_storage_and_domain.py # 纯 Python 单元测试（包结构、SQLite 协议、半透明拦截、体素几何）
├── pyproject.toml               # Python 工程元数据与检查配置
├── .editorconfig                # 跨编辑器编码与缩进规范
├── .gitignore                   # 忽略构建产物（dist/*.zip）、工程文件（*.blend*）与数据库（*.sqlite）
└── LICENSE                      # MIT 开源许可证
```

> **版本控制边界**：本代码仓库**不追踪**任何 `.blend` 制作工程、`.sqlite` 材质数据库或打包生成的 `.zip` 安装包。构建产物统一输出到被忽略的 `dist/` 目录。

---

## 打包与安装

### 1. 构建可安装插件 ZIP

在仓库根目录运行打包脚本（仅依赖 Python 3.11+ 标准库，打包前会自动执行全模块 AST 语法与相对导入符号校验）：

```bash
python scripts/package.py
```

默认生成 `dist/mc_pbr_manager.zip`（归档内顶层目录为 `mc_pbr_manager/`，仅含纯净 `.py` 源码，不含 `.git`、`docs`、`tests` 或 `__pycache__`）。

### 2. 在 Blender 5.1+ 中安装

1. 打开 Blender，进入 `Edit > Preferences > Add-ons`。
2. 点击右上角下拉菜单 `Install from Disk...`，选择 `dist/mc_pbr_manager.zip`。
3. 启用 **Material: MC PBR Model and Texture Manager**，展开插件设置，选择可信的游戏程序。此设置不随工程分发。发布要求 Blender 的 Python 提供 `sqlite3.Connection.serialize()`，没有该能力时会取消发布。
4. 在 3D 视图按 `N` 打开「MC PBR」。需要独立绘制时，可在任意编辑器左上角切换至 **`MC PBR 工作台`**，或点击顶部菜单 `Window > 打开 MC PBR 工作台独立窗口`。

---

## 开发测试

无需启动 Blender，即可在标准 Python 3.11+ 环境下运行静态结构校验与双 SQLite 存储引擎单元测试：

```bash
python -m unittest discover -s tests -v
python scripts/package.py --check-only
```

---

## 生成示例与联调

以下命令在插件仓库执行。请按实际位置设置 `GAME` 和 `MODELS`。每次生成使用一个新目录，脚本仅在该目录创建独立游戏库和模型副本。提供相同版本的 `bpy` Python 环境时也可直接用 Python 执行脚本。

```bash
GAME=/path/to/RustMinecraft/target/debug/minecraft
MODELS=/path/to/RustMinecraft/crates/mc-content/models
blender -b --factory-startup --python-exit-code 1 --python scripts/build_examples.py -- --game "$GAME" --models "$MODELS" --output dist/examples
blender -b --factory-startup --python-exit-code 1 --python scripts/build_examples.py -- --game "$GAME" --models "$MODELS" --output dist/blocks --all-models
blender -b --factory-startup --python-exit-code 1 --python tests/blender_integration.py -- --game "$GAME" --models "$MODELS"
```

使用 Blender 5.1.2 的 `bpy` 环境时可直接运行 `python tests/blender_integration.py --game "$GAME" --models "$MODELS"`，生成工程同理。后台脚本只在新目录运行；不会调用桌面会话中的插件偏好设置。联调会检查画布、活动纹理节点和预览是否一致，保存重开后发布，再从游戏包回读粗糙度像素。后台测试不覆盖桌面窗口事件；桌面验证需另用安装包和工程副本，手动检查笔刷与预览手感。

`examples.blend` 含镂空炉膛、切石机、双格门、长凳、栅栏、火把、整块和半砖，`drafts/` 有 8 个草稿，仅 6 个已注册模型发布。`blocks.blend` 含全部 36 个可制作定义。每个工程连同 `library.sqlite`、`assets/models/` 和 `assets/pbr/materials.sqlite` 一起移动。构建会回读发布结果，核对三角形、绕序、逐角 UV、材质、轴心、交互框和灯；重新编码的 GLB 不要求字节相同。

## 文档导航

- [文档总索引](docs/README.md)
- [分层架构与关键机制](docs/architecture.md)
- [制作母库、标准 PNG 与 v2 游戏包](docs/sqlite-protocol.md)
- [材质绘制与游戏发布工作流](docs/workflow.md)
