# 梦境世界素材

## 桌面静态检查（W1）

桌面“梦境 → 世界 → 酒馆资源预览”仅接收用户选中的文件或文件夹。检查不发出网络请求，不使用后端模型，不持久化，不影响手机及管理面设置。每批最多检查 64 份、合计 48 MiB、单文件 16 MiB。PNG 限 4096 个块，候选元数据共 12 MiB，单份解码 JSON 最多 4 MiB。每份最多 1000 条、单条文本最多 512 Ki 字符。失败逐项报告，取消丢弃结果。

本地入口 `inspectResources(files, signal?)` 按文件顺序产生报告。分类键 kind 是 card、book、preset、regex、script、unknown 之一。group 是 ready、convert、host、unknown 之一。PNG 优先 ccv3，其次 chara。相同指纹只展开一次。标签与依赖为静态线索，不能据此保证模型会生成、控件能点击或外部资源可用。独立脚本不与同目录人物卡绑定。

合成示例（省略指纹及其前缀）如下。

```json
{
  "name":"fixture.png", "kind":"card", "version":"3.0", "group":"host",
  "character":"Actor", "aliases":[], "notes":["different","noClicks","offline"],
  "entries":[
    {"path":"data.first_mes","kind":"first_mes","text":"<menu>","enabled":true,"tags":["menu"]},
    {"path":"data.extensions.regex_scripts.0","kind":"regex","features":["button","script","request","remote"],"unsupported":["display"]}
  ]
}
```

W2 可取用户选中并预览的纯文本、来源指纹、稳定条目标识、顺序、启停、常驻与字面关键词，及明确选择的本地交互类型。传输不得包含原件路径、脚本、正则、HTML、凭据、完整生成预设或未经选择的目录内容。W3 只读标签、功能线索和缺失原因，禁止执行第三方输入。

## 世界书增强 v1

POST /dream/world-casts 的 plan 可含 lore={version:1,budget:1–6000,depth:0–4,limit:1–64}，三项均为整数。未提供沿用旧静态与直接匹配。桌面本地报告仅在用户选择增强后添加此配置。禁用条目不发送。常驻走原有 6000 字独立预算。动态条目扫描本轮与最近五条正文以及常驻素材，命中一次后其原文可触发下一层。每层按 order 稳定升序，深度 0 只直接匹配。字数按原文 Unicode 码点，计数按不同文本，超限跳过且不参与递归。最终注入按 order 稳定升序。关键词按字面忽略大小写。原始文件及未选文本不离开本机。手机保持原有路径。
