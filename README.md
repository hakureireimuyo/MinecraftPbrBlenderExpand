# MC PBR Model and Texture Manager 5.0

在 Blender 5.1+ 中同时编辑多个模型、摆放实例、绘制九通道 PBR 材质，并绑定交互框和点光源。每个方块 ID 只制作一个模型。游戏负责记录每次放置的朝向、挂法和开关状态。

**从这里开始** · [模型、材质与绑定操作](docs/models.md) · [像素绘制和调色](docs/workflow.md)

1. 在配套的 RustMinecraft 中运行 `minecraft roster`。在 3D 视图中按 `N`，打开「MC PBR」，将游戏库指向 `assets/pbr/materials.sqlite`。
2. 选择方块并载入模型，或在游标处新建整块、半砖、火把、网格或实体。使用「放置实例」反复布景。可直接预览墙挂火把、上半砖和四个朝向的熔炉。
3. 默认立方体边长 2 BU，正好对应游戏一格，使用六面配对。其他方块统一用网格、活动 UV 和原生材质槽。火把只用一张展开图，在自发光通道绘制发光区域。
4. 设置占格，分别编辑碰撞和选取。点灯必须显式绑定。先保存 `.blend` 和 `library.sqlite`，再发布材质和模型。可用 `minecraft models` 校验模型库。

5.0 配套 MCMD v2。使用新版游戏自带的完整模型库并重新同步名单。旧版 MCMD v1 无法直接载入，请保留旧工程和材质库。当前 34 个方块定义覆盖 48 个静态状态。熔炉已注册，门、栅栏、切石机仍为制作示例。程序可按节点和光源 ID 操控单个实例。骨架与实体专用框保留在 `.blend`。

---

## 仓库目录结构

```text
MinecraftPbrBlenderExpand/
├── mc_pbr_manager/              # Blender 可安装插件包核心源码
│   ├── __init__.py              # bl_info 元信息与插件生命周期入口
│   ├── core.py                  # 统一领域与生命周期门面（Facade）
│   ├── domain/                  # 领域模型与业务规则层
│   │   ├── models.py            # MCMD 编解码、校验和局部合并发布
│   │   ├── channels.py          # 9 通道规格、默认中性值与六面方位常量
│   │   ├── records.py           # 场景状态查询、双库路径解析与半透明资格判定
│   │   ├── texture_sets.py      # 材质资产 CRUD、脏画布增量刷盘与高度转法线烘焙
│   │   └── blocks.py            # 游戏方块名册同步、面分辨率/半透明校验与原子发布
│   ├── storage/                 # 持久化与内存像素层
│   │   ├── db.py                # 双 SQLite 存储引擎、DDL 与 9 通道 zlib 二进制编解码
│   │   ├── images.py            # 纯内存 bpy.types.Image 像素读写与脏标记管理
│   │   └── handlers.py          # Blender 保存/加载/撤销持久化生命周期钩子
│   ├── studio/                  # 3D 预览台与几何浮雕层
│   │   ├── assets.py / mesh_uv.py # 定义、实例、框、灯、材质槽与活动 UV
│   │   ├── templates.py         # 连通火把网格、UV、灯与放置变换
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
│   ├── sqlite-protocol.md       # 双 SQLite 表结构与 9 通道二进制编码规范
│   └── workflow.md              # 美术制作、调色、预览与游戏联调完整工作流
├── scripts/
│   ├── build_examples.py        # 生成可移植示例或完整模型工程
│   └── package.py               # AST 静态导入校验与纯净 Blender 插件 ZIP 打包脚本
├── tests/
│   ├── blender_integration.py    # Blender 与真实游戏可执行文件联调
│   ├── test_models.py            # MCMD 与发布失败保护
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
3. 启用 **Material: MC PBR Model and Texture Manager**。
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
MODELS=/path/to/RustMinecraft/assets/models/blocks.mcmodel
blender -b --factory-startup --python-exit-code 1 --python scripts/build_examples.py -- --game "$GAME" --models "$MODELS" --output dist/examples
blender -b --factory-startup --python-exit-code 1 --python scripts/build_examples.py -- --game "$GAME" --models "$MODELS" --output dist/blocks --all-models
blender -b --factory-startup --python-exit-code 1 --python tests/blender_integration.py -- --game "$GAME" --models "$MODELS"
```

打开 `examples.blend` 查看镂空炉膛、切石机、双格门、栅栏、火把、整块和半砖。`blocks.blend` 包含游戏已发布的全部静态模型。两个工程使用独立的相对路径，请连同配套文件夹一起移动。集成测试在临时项目借用已有状态验证发布，结束后自动清理。

## 文档导航

- [文档总索引](docs/README.md)
- [分层架构与关键机制](docs/architecture.md)
- [双 SQLite 数据库与 9 通道二进制协议](docs/sqlite-protocol.md)
- [材质绘制与游戏发布工作流](docs/workflow.md)
