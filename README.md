# MC PBR Texture Set Manager (`v3.2`)

面向 **Blender 5.1+** 的 Minecraft 像素级 PBR 材质制作、调色、三维浮雕预览与**双 SQLite 二进制数据库同步**插件。

全流程采用**纯内存画布（`bpy.types.Image`）+ 双同构 SQLite 二进制库（`format_version = 1`）**，不经过任何外部 PNG 文件读写、OCIO 色彩空间折损或 JSON 清单：

- **独立编辑器入口**：在任意分栏左上角「编辑器类型」中选择 **`MC PBR 工作台`**（或通过顶部菜单 `Window > 打开 MC PBR 工作台独立窗口`），与 Blender 原生 `属性 (Properties)` 面板完全独立并存、随时无损切换。
- **双调色板与 9 独立逻辑通道**：内置 16 级 **4 位灰度固定调色板**（附当前通道精确中性值一键复位）与 **已用颜色历史色板**（颜色画布落笔自动采集、支持吸管提取与 `library.sqlite` 持久化）；将 `Metallic` 与电介质 `F0`、`Color` 与 `Opacity` 彻底解耦为 9 个独立无损通道。
- **三维预览台与有符号像素几何浮雕**：自动构建含标准方块、六面展平采样卡以及地铺/墙面/阶梯连续体素阵列的场景局部预览台，支持固定 `±1/64` 方块基准的像素法线与 Geometry Nodes 实体凹凸浮雕预览。
- **官方方块名单约束与原子发布**：只读同步游戏资源库 `materials.sqlite` 中的真实方块 ID 与半透明渲染管线声明（严禁不透明方块绑定带 `opacity` 半透明通道的材质），一键将有效配对与被引用的材质二进制数据原子发布至游戏库。

---

## 仓库目录结构

```text
MinecraftPbrBlenderExpand/
├── mc_pbr_manager/              # Blender 可安装插件包核心源码
│   ├── __init__.py              # bl_info 元信息与插件生命周期入口
│   ├── core.py                  # 统一领域与生命周期门面（Facade）
│   ├── domain/                  # 领域模型与业务规则层
│   │   ├── channels.py          # 9 通道规格、默认中性值与六面方位常量
│   │   ├── records.py           # 场景状态查询、双库路径解析与半透明资格判定
│   │   ├── texture_sets.py      # 材质资产 CRUD、脏画布增量刷盘与高度转法线烘焙
│   │   └── blocks.py            # 游戏方块名册同步、面分辨率/半透明校验与原子发布
│   ├── storage/                 # 持久化与内存像素层
│   │   ├── db.py                # 双 SQLite 存储引擎、DDL 与 9 通道 zlib 二进制编解码
│   │   ├── images.py            # 纯内存 bpy.types.Image 像素读写与脏标记管理
│   │   └── handlers.py          # Blender 保存/加载/撤销持久化生命周期钩子
│   ├── studio/                  # 3D 预览台与几何浮雕层
│   │   ├── stage.py             # 场景局部预览台集合构建与 3D 视口相机聚焦
│   │   ├── stacks.py            # 连续体素阵列几何生成（地铺 / 墙面 / 阶梯，无内部重合面）
│   │   ├── materials.py         # Principled BSDF + 逐像素前向差分高度/切线法线节点图
│   │   ├── preview.py           # 方块六面材质绑定与 Image Editor 绘制画布联动
│   │   └── relief.py            # Geometry Nodes 有符号像素几何浮雕生成器
│   └── ui/                      # 界面、属性、操作符与独立工作台层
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
│   └── package.py               # AST 静态导入校验与纯净 Blender 插件 ZIP 打包脚本
├── tests/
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
3. 启用 **Material: MC PBR Texture Set Manager**。
4. 在任意编辑器左上角切换至 **`MC PBR 工作台`**，或点击顶部菜单 `Window > 打开 MC PBR 工作台独立窗口`。

---

## 开发测试

无需启动 Blender，即可在标准 Python 3.11+ 环境下运行静态结构校验与双 SQLite 存储引擎单元测试：

```bash
python -m unittest discover -s tests -v
python scripts/package.py --check-only
```

---

## 文档导航

- [文档总索引](docs/README.md)
- [分层架构与关键机制](docs/architecture.md)
- [双 SQLite 数据库与 9 通道二进制协议](docs/sqlite-protocol.md)
- [材质绘制与游戏发布工作流](docs/workflow.md)
