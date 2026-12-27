# 双 SQLite 数据库与 9 通道二进制协议 (`format_version = 1`)

**数据协议** · [返回文档导航](README.md)

本插件与 Rust 游戏运行时共享**材质表结构（`format_version = 1`）与 9 通道原始像素二进制协议**，全链路不经过 PNG 编解码、OCIO 色彩空间转换或 JSON 清单。

---

## 一、双库分工

1. **制作资产母库（`library.sqlite`，`meta.kind = 'library'`）**
   - 由 Blender 插件独占读写（默认相对 `.blend` 路径 `//library.sqlite`）。
   - 保存全部绘制中、半成品、未绑定及已完成的材质 9 通道数据、本地未发布的方块面配对草稿，以及 `meta.used_colors` 已用颜色历史（`#RRGGBB` 列表）。
2. **游戏资源库（`materials.sqlite`，`meta.kind = 'pack'`）**
   - 默认路径 `//../pbr/materials.sqlite`。
   - **游戏侧写入方块名册**：运行 `minecraft roster` 将已注册材质槽的稳定字符串 ID 及半透明渲染管线标记（`block_roster.translucent`）无损增量同步至 `block_roster` 表。
   - **插件侧原子发布**：插件只读同步 `block_roster` 名单（禁止自定义虚拟方块）；点击「发布到游戏」时，在单个 SQLite 事务内校验半透明合法性，并将有效面配对及**实际被引用的材质通道二进制行**同步写入 `materials.sqlite`（未绑定的草稿材质留在 `library.sqlite`）。

> 两个 `.sqlite` 文件均属于二进制资产数据文件，在插件仓库与游戏代码仓库中均由 `.gitignore` 忽略，仅在构建游戏发行包时通过打包脚本校验并打入发行 ZIP。

---

游戏运行 `minecraft roster` 时在游戏库中刷新 `model_roster(state_key TEXT PRIMARY KEY, block_id TEXT NOT NULL, mode TEXT NOT NULL)`。插件只读此表，以 `block_id` 合并同一方块的状态，拒绝冲突的模式。`block` 允许普通方块定义，`cube` 限定默认立方体，`procedural` 留给游戏专用渲染。UV 网格按名字直接引用 `materials`，可以与六面绑定共用材质。网格节点、框与光源见 [MCMD 协议](models.md)。

## 二、SQLite 表结构（DDL）

```sql
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materials (
    name            TEXT PRIMARY KEY,
    resolution      INTEGER NOT NULL CHECK (resolution IN (16, 32, 64, 128)),
    normal_mode     TEXT NOT NULL DEFAULT 'HEIGHT' CHECK (normal_mode IN ('HEIGHT', 'IMAGE')),
    normal_strength REAL NOT NULL DEFAULT 1.0,
    enabled_mask    INTEGER NOT NULL DEFAULT 3
);

CREATE TABLE IF NOT EXISTS material_channels (
    material    TEXT NOT NULL REFERENCES materials(name) ON DELETE CASCADE,
    channel     TEXT NOT NULL CHECK (channel IN (
        'color', 'opacity', 'normal_xy', 'ao', 'height',
        'roughness', 'metallic', 'f0', 'emissive'
    )),
    state       TEXT NOT NULL CHECK (state IN ('default', 'constant', 'texture')),
    const_value BLOB NOT NULL,
    data_blob   BLOB,
    PRIMARY KEY (material, channel)
);

CREATE TABLE IF NOT EXISTS block_roster (
    block_id     TEXT PRIMARY KEY,
    sort_order   INTEGER NOT NULL,
    mode         TEXT NOT NULL DEFAULT 'all' CHECK (mode IN ('all', 'faces')),
    all_material TEXT NOT NULL DEFAULT '',
    translucent  INTEGER NOT NULL DEFAULT 0 CHECK (translucent IN (0, 1))
);

CREATE TABLE IF NOT EXISTS block_faces (
    block_id TEXT NOT NULL REFERENCES block_roster(block_id) ON DELETE CASCADE,
    face     TEXT NOT NULL CHECK (face IN ('top', 'bottom', 'front', 'back', 'left', 'right')),
    material TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (block_id, face)
);
```

---

## 三、9 个独立逻辑通道与字节布局

- **常数折叠（Constant Folding）**：当整张通道贴图所有纹素同值时，不存储像素阵列（`data_blob = NULL`），仅存储 `1～3` 字节 `const_value`；若恰好等于通道默认中性值则 `state = 'default'`，否则 `state = 'constant'`。
- **原始栅格（Raw Texture Blob）**：存在逐纹素变化时 `state = 'texture'`，`data_blob` 存储按**顶行到底行、左列到右列（Top-Down Row-Major）**连续排列的 `u8` 字节流经标准 `zlib`（level 6）无损压缩后的二进制块。解压后字节长度严格等于 `resolution × resolution × 每纹素字节数`。（Blender 内存 `Image.pixels` 为底行优先，编解码时由 `storage/db.py` 自动翻转行序）。

| `channel` | 每纹素字节 | `default` 中性值 | 物理与渲染语义 |
| --- | ---: | --- | --- |
| `color` | `3` (`RGB8`) | `[128, 128, 128]` | sRGB 基础反射率颜色 |
| `opacity` | `1` (`R8`) | `[255]` | 线性不透明度（`255` 不透明，`1..254` 半透明，`0` 全透明；**仅 `translucent = 1` 的方块可绑定开启此通道的材质**） |
| `normal_xy` | `2` (`RG8`) | `[128, 128]` | 切线空间法线 XY（`+X` 向右、`+Y` 向上，`128` 为零偏转；正 Z 分量由运行时与预览节点重建） |
| `ao` | `1` (`R8`) | `[255]` | 材质环境光遮蔽（`255` 无遮蔽，`0` 全遮蔽） |
| `height` | `1` (`R8`) | `[128]` | 有符号像素高度（固定共同物理基准：`128` 零位，`0` 内凹 `1/64` 格，`255` 外凸 `1/64` 格，不可调强度） |
| `roughness` | `1` (`R8`) | `[128]` | 线性粗糙度（`0` 镜面，`128` ≈ `0.5`，`255` 完全粗糙） |
| `metallic` | `1` (`R8`) | `[0]` | 独立金属度（`0` 电介质，`255` 纯金属，不再与 F0 混用同一通道） |
| `f0` | `1` (`R8`) | `[10]` | 独立电介质菲涅耳反射率 F0（完整 `0..255` 量程，默认 `10` ≈ `0.04`） |
| `emissive` | `1` (`R8`) | `[0]` | 自发光强度（完整 `0..255` 量程，`0` 不发光） |

---

## 四、六面方位与校验不变量

1. **六面命名约定**：`top (+Z)`、`bottom (-Z)`、`front (-Y/南)`、`back (+Y/北)`、`left (-X/西)`、`right (+X/东)`。
2. **多面显式清空语义**：`mode = 'faces'` 且至少绑定一个面的方块，在发布时会为未绑定的其余面写入 `material = ''` 的显式记录，用于在多材质包叠加时显式清除低优先级包的该面绑定并回退纯色。
3. **同方块单分辨率约束**：同一方块六个面绑定的所有材质必须具有相同分辨率（`16 / 32 / 64 / 128`），跨方块不同材质可自由混用不同分辨率。
4. **半透明管线双向守卫**：
   - 已绑定到任何 `translucent = 0` 不透明方块的材质，UI 锁定禁止开启 `Opacity` 通道；
   - 开启了 `Opacity` 通道（或 `opacity` 非默认 `255`）的材质，在 UI 选择与 `publish_to_game_db` 事务写入双层拦截向不透明方块的绑定。
