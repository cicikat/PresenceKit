# T4 状态头部归档（2026-11-25 检查点）

> 归档说明（2026-12-02，文档内容修订第 1 批）：以下两段原文是
> `docs/contracts/session-scope-contract.md` 与 `docs/contracts/backend-integration.md`
> 头部的 T4 施工/验收检查点记录。cici 已于 2026-12-02 确认 T4 验收完成，
> 按生命周期规则，过程记录沉入 archive，契约正文保留在现行区。
> 原文逐字保留，仅相对链接按本文件所在目录修正。

## A. session-scope-contract.md 原头部

## T4 当前实现与验收边界（2026-11-25，partial）

本检查点已删除相关 HTTP 入口的无 Session → active-character 分支；缺少 Header 返回
422 `session_scope_required`，未知/过期返回 404 `session_not_found`，跨 token/角色返回明确拒绝。
产物下载/预览与转写也要求同一 grant；桌面持久回执加入角色命名空间。
桌面按连接和角色持有内存 grant；过期或拒绝不自动新建并重放请求，重新打开窗口才重新绑定。
手机同步停止失效后的自动重绑重发。mobile poll/ACK 仍为 owner 共享游标。

实现已合并：后端 PR #38（历史基线 `3d24c0e077698db6e48a106146e1fdcb107b2302`）、
桌面 PR #14（`c497124a8876204ba1c08d2d53af137084e61ff1`）、手机配套基线
`24b8867b11e43e14f130a3f63c417c3420a9275a`。没有生产部署授权。
手机为 PR #21。三仓 matrix、独立审查及完整设备验收分别记录；自动测试通过不等于设备通过。
当前新证据与未完成项见 [T4-02](t4-02-final-acceptance.md)。
见 [T4 施工记录](migration-cutover-t4.md)。下方明确标为历史的 B 阶段表格
仅记录切断前实现，不能据此接入当前后端。

## B. backend-integration.md 原状态注记

后端 PR #38、桌面 PR #14、手机 PR #21 已合并；媒体读取补丁随后端 #41 合并。
当前验收为 partial；用户同日后续授权后端 VPS 部署并已完成，健康和 Session 签发复核通过。
合并或部署不代表设备验收通过。
