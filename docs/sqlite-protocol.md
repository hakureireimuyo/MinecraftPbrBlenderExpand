# 制作母库、标准贴图与 v2 游戏包

**数据协议** · [返回文档导航](README.md)

**两库不同构，不能互换。** `library.sqlite` 留在制作端；游戏只接收 `materials.sqlite` 中的标准文件原件、名单和绑定。插件不升级旧游戏库，不把母库拷贝为游戏包。

---

## 一、双库分工

1. **制作资产母库（`library.sqlite`，`kind = library`、`format_version = 1`）**
   - 由 Blender 插件独占读写（默认相对 `.blend` 路径 `//library.sqlite`）。
   - 保存全部绘制中、半成品、未绑定及已完成的材质 9 通道数据、本地未发布的方块面配对草稿，以及 `meta.used_colors` 已用颜色历史（`#RRGGBB` 列表）。
2. **游戏资源库（`materials.sqlite`，`kind = pack`、`format_version = 2`）**
   - 默认路径 `//../pbr/materials.sqlite`。
   - 由 `minecraft roster --output <新包.sqlite>` 创建。插件发布目标须有 `meta`、`sqlar`、`block_roster`、`block_faces` 和 `model_roster` 五张表；无名单的纯原件包请先用游戏补齐。含制作表的包不能使用。
   - `sqlar(name, mode, mtime, sz, data)` 存未二次压缩的普通文件。插件写 `mode = 0100644`（八进制）、`mtime = 0`、`sz = length(data)`，BLOB 是完整的 `models/blocks/<ID>.glb` 或 `textures/<名称>/<用途>.png`。材质键使用 1 至 63 个小写英文字母、数字、下划线或短横线，避开系统设备名。

仅游戏包可供游戏发行。`.blend`、母库、笔刷、调色记录和 `drafts/` 都不随游戏包分发。导出散文件也不包含配对关系，备份时请保留数据库及其已提交的 WAL 内容。

---

游戏运行 `minecraft roster` 时在游戏库中刷新 `model_roster(state_key TEXT PRIMARY KEY, block_id TEXT NOT NULL, mode TEXT NOT NULL)`。插件只读此表，以 `block_id` 合并同一方块的状态，拒绝冲突的模式。`block` 允许普通方块定义，`cube` 限定默认立方体，`procedural` 留给游戏专用渲染。网格节点、框、灯、具名槽与相对图片 URI 见 [GLB 交换约定](models.md#glb-交换约定)。

## 二、仅制作母库使用的表结构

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
| `normal_xy` | `2` (`RG8`) | `[128, 128]` | 切线空间法线 XY（`+X` 向右、`+Y` 向上，`128` 为零偏转；正 Z 分量在生成 PNG 时补齐） |
| `ao` | `1` (`R8`) | `[255]` | 材质环境光遮蔽（`255` 无遮蔽，`0` 全遮蔽） |
| `height` | `1` (`R8`) | `[128]` | 有符号像素高度（固定共同物理基准：`128` 零位，`0` 内凹 `1/64` 格，`255` 外凸 `1/64` 格，不可调强度） |
| `roughness` | `1` (`R8`) | `[128]` | 线性粗糙度（`0` 镜面，`128` ≈ `0.5`，`255` 完全粗糙） |
| `metallic` | `1` (`R8`) | `[0]` | 独立金属度（`0` 电介质，`255` 纯金属，不再与 F0 混用同一通道） |
| `f0` | `1` (`R8`) | `[10]` | 独立电介质菲涅耳反射率 F0（完整 `0..255` 量程，默认 `10` ≈ `0.04`） |
| `emissive` | `1` (`R8`) | `[0]` | 自发光强度（完整 `0..255` 量程，`0` 不发光） |

---

## 四、每个发布套装的六张 PNG

[标准图输出](../mc_pbr_manager/storage/png.py)使用 Blender 的 PNG 写入器，输出顶行优先、每通道 8 位、同一套同一尺寸的静态图片。即使关闭通道也用中性图完整替换，避免残留旧图或尺寸冲突。游戏读取其他工具制作的包时允许省略可选图。

| 原件 | 样本 |
| --- | --- |
| `basecolor.png` | RGBA，sRGB 基础色加线性不透明度，不预乘；Alpha 为零也保留 RGB |
| `normal.png` | 线性 RGB，保留 XY 原字节；以 `(XY - 128) / 127` 还原方向，补 `sqrt(max(0, 1 - x² - y²))`，不翻转绿色 |
| `orm.png` | 线性 RGB，依次为 AO、粗糙度、金属度，不转换成运行时光滑度 |
| `emissive.png` | sRGB 彩色发光。先将基础色转线性，乘标量强度，再转回 sRGB，不把标量直接复制三次 |
| `height.png`、`f0.png` | 两张独立线性灰度图。游戏具名套装的扩展语义，不属于 glTF 核心槽 |

## 五、六面方位与校验不变量

1. **六面命名约定**：`top (+Z)`、`bottom (-Z)`、`front (-Y/南)`、`back (+Y/北)`、`left (-X/西)`、`right (+X/东)`。
2. **多面显式清空语义**：`mode = 'all'` 且整块材质为空表示不声明。`faces` 下缺行继承下层，空字符串清除下层绑定并回到内置回退。已有稀疏配对不因同步或发布模型而补齐；本地六面草稿一经发布按六个面完整写入，未选的面为显式清空。
3. **同方块单分辨率约束**：同一方块六个面绑定的所有材质必须具有相同分辨率（`16 / 32 / 64 / 128`），跨方块不同材质可自由混用不同分辨率。
4. **半透明管线双向守卫**：
   - 已绑定到任何 `translucent = 0` 不透明方块的材质，UI 锁定禁止开启 `Opacity` 通道；
   - 发布时按写入后的实际配对检查本批材质，包括只更新贴图而没有编辑的面；已启用 `Opacity` 或不透明度非默认的套装不得绑定不透明方块。游戏还会独立按注册表检查最终像素。

## 六、一次发布的提交边界

1. 保存制作母库，生成本次选择的 GLB 和完整 PNG 套装。模型发布不替换六面配对，材质发布不替换模型。不删除无关原件。
2. [游戏包写入器](../mc_pbr_manager/storage/pack.py)在现有目标库上 `BEGIN IMMEDIATE`，写入本批配对和 SQLAR 原件。由同一连接的 `serialize()` 生成临时快照，包含此前已提交的 WAL 内容与本事务待提交的行，不替换正在使用的数据库。
3. 调用用户指定的 `minecraft pack check --combine <临时快照>`。成功才提交；SQL 失败、游戏拒绝、快照不可用或校验超时（60 秒）均回滚此次游戏包修改。母库不参与跨库回滚，修改可以修正后重发。
4. 因为检查的是一个目标包，单独缺依赖的增量包不能作为插件发布目标。要做依赖底包的分层覆盖，请用游戏 `pack import` 与 `pack check --combine <底包> <覆盖包>`。
