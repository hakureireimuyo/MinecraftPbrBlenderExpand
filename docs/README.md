# 文档导航

本目录收录 `MC PBR Model and Texture Manager` 插件的架构设计、二进制数据库协议与美术工作流说明：

| 文档 | 内容摘要 |
| --- | --- |
| [在 Blender 中制作方块模型](models.md) | 多模型布景、双格门铰链、长凳转向、半砖和锯片、镂空熔炉、独立框、点灯绑定与 MCMD 格式 |
| [分层架构与关键机制](architecture.md) | `domain` / `storage` / `studio` / `ui` 四层职责划分、依赖方向、独立工作台实现原理及 Blender 撤销安全机制 |
| [双 SQLite 与 9 通道二进制协议](sqlite-protocol.md) | `library.sqlite` 与 `materials.sqlite` 同构 DDL、9 个逻辑通道字节布局、常数折叠、`zlib` 压缩及半透明管线校验契约 |
| [材质绘制与游戏发布工作流](workflow.md) | 从游戏侧 `minecraft roster` 同步方块名单，到 Blender 工作台内存绘制、调色板使用、3D 浮雕预览及原子发布的全流程操作指南 |
