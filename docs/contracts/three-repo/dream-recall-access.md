# 单场回忆权限

桌面回放使用 `activity`，主人取后端配置。旧版客户端和手机继续只读回放，原接口不变。旧服务器没有这个入口时保留回放，提示暂时无法核对。没有全局开关。

- GET `/dream/recall-access?char_id=…` 返回 counts（available、pending、isolated、damaged，缺项为零）、reasons 和 partial。最多 256 档或 32 MiB，按档案计数。
- 增加 dream_id 预览单场，返回 char_id、status、reviewable，可查或可确认时有 visible_turns、world。仅可确认的旧梦返回 preview，十分钟或进程重启失效。先在回放中查看内容，核对这一场属于本人和目标角色且为普通梦或剧本梦。
- POST 同一路径，JSON 传 char_id、dream_id、preview、enabled 布尔值。返回 status。重复同一请求幂等，撤销后之前的授权请求及引用均失效。409 需重新预览，422 表示请求格式错误。只允许逐场确认。
- 主人未知、证据冲突、镜梦、分叉和其他隔离场次不可认领。对剧本只查询档内双方可见的发言，排除控制块和私有字段，不读取剧本。自动印象仍不对剧本开放。

确认记录属于私有运行状态，位于角色梦境目录 recall_access 下。只存版本指纹、决定和幂等凭据，按主人、角色和场次分隔。受离线备份 data 范围保护。恢复替换文件会改变文件身份，需重新确认。只读排障使用上述 GET。回退时停用新入口并保留原档及确认记录。
