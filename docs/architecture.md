# 分层架构与关键机制

**架构设计** · [返回文档导航](README.md)

插件核心包 `mc_pbr_manager/` 按职责拆分为四个子包与一个门面模块（`core.py`）。制作保存与游戏发布是两条独立路径。

## 一、四层包结构与职责边界

`ui/models.py` 把 3D 视图操作交给 `studio/assets.py`，通过对象指针、原生父级和集合实例组织各个定义。`studio/templates.py` 生成可直接编辑的火把。`studio/mesh_uv.py` 读取求值后网格、节点原点、逐角 UV 和材质槽。`domain/models.py` 只描述和校验制作快照；它不是磁盘格式。详细约定见[模型制作](models.md)。

```text
ui/  (props, palette, operators, panels, workbench)
 │   负责 Blender RNA 属性注册、交互操作符、色板图标及独立「MC PBR 工作台」面板渲染
 ▼
core.py  (Facade)
 │   向 UI 层暴露稳定的业务与预览编排入口
 ▼
domain/  (channels, records, texture_sets, blocks, models, publication)
 │   定义 9 通道常量、场景数据查询、材质集生命周期、官方方块名单校验与发布编排
 ├──▶ storage/  (db, images, handlers, png, pack)
 │      制作母库、画布和保存钩子；标准 PNG、v2 名单、SQLAR 与事务检查
 └──▶ studio/   (assets, mesh_uv, gltf, gltf_import, stage, stacks, materials, preview, relief)
        场景对象、网格读写、内置 glTF 接口、预览台与 Geometry Nodes 像素浮雕
```

### 纯 Python 可测试隔离

- `domain/channels.py`、`domain/models.py`、`storage/db.py`、`storage/pack.py` 与 `studio/stacks.py` 不依赖 `bpy`；顶层 `mc_pbr_manager/__init__.py` 在非 Blender 环境下自动跳过 `bpy` 导入。
- 因此可在 CI 或命令行中直接通过标准库 `unittest` 测试 SQLite 表结构迁移、常数折叠、半透明方块绑定拦截、体素外露面剔除及打包校验。

---

## 二、核心机制说明

### 1. 内存绘制与增量刷盘

- `studio/preview.py` 区分用户选材和恢复列表索引。重载母库与名单时用 `restoring_selection()` 暂停选择回调，再按预览目标同步材质、活动纹理节点和画布。`storage/handlers.py` 在加载完成后记住当前对象及槽位，避免 `ui/models.py` 的首次轮询覆盖保存的绘制目标。
- 每个启用的通道对应一张内存 `bpy.types.Image`（`filepath = ""`，开启 `use_fake_user`），颜色通道使用 `sRGB`，其余物理数据通道统一使用 `Non-Color`。
- `ui/palette.py` 的后台非模态定时器（避开正在进行的笔刷模态操作）在检测到 `image.is_dirty` 时：
  1. 自动对比像素指纹，将 `Color` 画布上新增的像素艺术笔触（单次 1～8 种新颜色）记入已用色板；
  2. 调用 `texture_sets.flush_dirty_sets()` 将变更材质增量 `UPSERT` 到 `library.sqlite`；
  3. 通过内存 `img.pack()` 清除 Blender 底层的 `IB_BITMAPDIRTY` 标记，关闭 Blender 时不会弹出「外部未保存图像文件」干扰提示。

### 2. 独立「MC PBR 工作台」编辑器类型（`ui/workbench.py`）

- 注册自定义节点树 `MCPBR_NT_workbench` 使 **`MC PBR 工作台`** 原生出现在任意编辑器左上角的「编辑器类型」下拉菜单中。
- 选中该入口后，区域切换为固定绑定到隐藏标记世界 `.MC_PBR_Workbench_Pin` 的 `PROPERTIES` 空间：
  - 通过包装非本插件 `PROPERTIES/WORLD` 面板的 `poll` 方法，仅在被标记的工作台空间内隐藏原生世界属性面板，渲染插件专属的分类导航栏（全部 / 绘制与调色 / 方块与预览 / 材质资产库）与顶部操作栏（保存、发布到游戏、数据库路径设置）。
  - 原生 `属性 (Properties)` 编辑器未绑定该标记，保持 100% 原版行为；从工作台左上角切回 `属性` 或其它编辑器前自动解绑标记，无需额外「返回」按钮。

### 3. 撤销安全的像素几何浮雕（`studio/relief.py`）

- 开启「像素几何浮雕」后，为预览方块、六面展平卡与地铺/墙面/阶梯阵列动态挂载 Geometry Nodes 修改器 `MC · 像素浮雕`。
- 浮雕瓦片原型对象保持 `0` 材质槽（`totcol == 0`）且不挂入场景集合，材质完全在几何节点内部经 `GeometryNodeSetMaterial` 按面绑定；关闭浮雕或调整像素时仅原地更新网格几何或切换 `show_viewport`，绝不在定时器中跨撤销步销毁/替换 `Object.data` ID，从而保证 Blender 差分 `MemFile` 撤销/重做绝对安全。

### 4. 从制作快照到标准原件

`studio/gltf.py` 将定义复制到临时场景，只建可见三角形、交互框和选中的灯节点，由 `bpy.ops.export_scene.gltf` 完成坐标转换和 GLB 写入。`glTF2ExportUserExtension` 通过调用上下文与导出 ID 限定作用域，恢复稳定的节点、材质名，并使用导出器的标准类型写入点灯及图片引用。普通「文件 → 导出」不参与。钩子未执行完整也算失败，场景、视图层和临时数据在退出时清理。

`studio/gltf_import.py` 复用 Blender glTF 导入器和访问器读取代码，仅将支持的静态结构映射回制作快照。几何缓冲必须内嵌，不从图片 URI 读取宿主文件或网络。`storage/png.py` 在临时场景中用 8 位非颜色画布、Raw 视图、无抖动和直通 Alpha 写图，不改变作者的渲染设置。

### 5. 校验实际待提交的包

`domain/publication.py` 刷新母库，按操作选择原件和配对。`storage/pack.py` 在写事务内用同一连接取得候选快照，调用用户在插件偏好设置中选择的游戏。校验失败、超时或写入错误均回滚，详见[存储约定](sqlite-protocol.md)。加载工程、自动保存和撤销钩子不运行外部程序。升级 Blender 时需复跑后台联调，尤其是内置 glTF 模块和扩展钩子。
