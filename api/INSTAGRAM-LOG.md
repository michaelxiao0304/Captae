# Instagram 多图帖解析修复（ub-mode）

## 复现与原因

用户链接：`https://www.instagram.com/p/Dgf9e4AmHar/`，一组 10 张图片。分享查询参数 `evlk` 由既有 URL 规范化逻辑移除，不影响帖子 ID。现网任务正确选择 AWS，执行端返回 `unsupported_media`。

AWS 隔离目录复现：gallery-dl 1.32.21 的游客请求被重定向到登录页；公开主页面没有素材结构。公开嵌入页明确声明 `GraphSidecar`，其完整素材位于 `ServerJS` 脚本内转义的 `contextJSON` → `gql_data.shortcode_media.edge_sidecar_to_children`。既有代码只尝试把整个 script 当 JSON 解码，漏掉此包装，随后为避免把封面冒充图集而返回 `unsupported_media`。yt-dlp 2026.11.23 能找到 10 个图片项，但逐项返回没有视频格式，不适合代替图集解析。

## 修复与验证

1. 阅读交接、设计与 ub-mode 指引；只读核对两端任务状态，并在 AWS 临时目录使用原工具复现，没有接入账号 Cookie 或修改正式任务。外部工具文档只作辅助，根因以当前服务器实际响应和源码为依据。
2. 先新增混合图/视频包装回归测试，观察包装脚本返回 `unsupported_media` 的失败，而纯 JSON 结构正常。
3. `api/media.py` 增加对包装脚本里 `contextJSON` 的 JSON 解码，复用已有 `meta_post` 的帖子 ID 核对和完整素材列表处理；不执行 JavaScript。格式损坏、缺少素材、其他帖子仍被拒绝。未改核心 Rust、CLI、下载工具版本、客户端接口和收费逻辑。
4. 本机 90 项 API 回归（89 通过，1 项原有可选真实 CLI 测试跳过），包括国内/海外 HTTP 转发与计费；AWS 隔离候选解析与完整 Engine.probe 均返回同帖 10 张图片。
5. 本次无 UI、翻译或依赖变更。crapper/dryer/mutator 工具不可用，未宣称执行；用针对性失败回归、完整 API 检查和真实来源验证替代。

部署及公网验证结果在完成后补充。
