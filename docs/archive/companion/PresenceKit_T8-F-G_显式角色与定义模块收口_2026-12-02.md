# T8-F / T8-G 补充施工（2026-12-02）

用户授权：先完成本两项，再继续 T9；T9 发布清单修复 #84 已合并，线上仅只读核对。
本单不部署、不重做 T7、不修改生产数据。每项独立验证、commit、push、合并。

## T8-F：名称消费者持有显式角色

- [x] 核对 QQ、媒体、Dream、scheduler、工具域每个 get_active_char_name 消费者的实际 scope；[逐项证据](../docs/archive/companion/migration-cutover-t8-f-g.md)。
- [x] 可信 char_id / invocation / Dream scope 贯穿；后台提案固定角色，无角色使用中性或拒绝语义。
- [x] 跨用户、跨角色、后台切换及无角色业务用例通过；旧 alias 与专用旧 helper 测试联删，两个角色错用负例实测失败。
- [x] 文档、AST 门禁及 registry 精确清单已同步；121/310/21 项各组通过，全量首轮与 UTF-8 复查详见报告，按规则独立提交、push、合并，CI 不冒用旧结果。

## T8-G：直接依赖定义模块

- [x] 已核对两个包的 root 符号/子模块消费者、main 和 Watch 路由属性调用；证据见报告。
- [x] 函数直接依赖 loop / triggers.watch，类型依赖 models / process_runner；源码和文档未找到受支持的 root Python SDK 契约。
- [x] 删除 root imports / __all__ 及 loop 对 Watch 的第二次重导出；118 项消费者回归、204 项架构检查通过，冷导入空目录前置修正后两项复查通过。
- [x] 当前项独立提交、push、合并后继续 T9；CI 与实机验收仍单独跟进，总单状态以最终 T9 证据为准。
